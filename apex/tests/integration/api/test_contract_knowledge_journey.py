"""Contract: knowledge journey — create KB, upload text/PDF/DOCX, search, delete."""

import asyncio
import io
import os
import uuid

import pytest
import pytest_asyncio
from docx import Document
from httpx import AsyncClient

from tests.integration.api.conftest import register_and_login

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)

# Text documents deliberately share most of their words so ranking is not trivially decided
# by disjoint vocabularies; only TEXT_PHRASE (the southern one) occurs in exactly one document.
TEXT_PHRASE = "the southern region reported falling revenue"
TEXT_DOCS = [
    {"content": "Quarterly report: the northern region reported steady revenue growth.", "source": "north.txt"},
    {"content": f"Quarterly report: {TEXT_PHRASE}.", "source": "south.txt"},
    {"content": "Quarterly report: the eastern region reported steady revenue growth.", "source": "east.txt"},
]
PDF_PHRASE = "quartz lighthouse manual"
DOCX_PHRASE = "velvet orbit handbook"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest_asyncio.fixture
async def pgvector_store(monkeypatch):
    """Explicit pgvector store shared by the ingestion task and the search route, whatever
    VECTOR_STORE_TYPE says, so this journey always exercises PgVectorStore."""
    from apex.api import providers
    from apex.core.config import settings
    from apex.services import document_ingestion_tasks
    from apex.storage.pgvector_store import PgVectorStore
    from apex.storage.vector_store import ApexVectorStore

    backend = PgVectorStore(
        settings.database_url,
        table_name=settings.vector_embeddings_table,
        embedding_dimension=settings.embedding_dimension,
    )
    store = ApexVectorStore(backend)
    monkeypatch.setattr(providers, "_vector_store", store)
    monkeypatch.setattr(document_ingestion_tasks, "create_vector_store", lambda: store)
    yield store
    await backend.close()


def make_pdf(text: str) -> bytes:
    """Build a minimal single-page PDF whose text layer is `text`."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return out


def make_docx(text: str) -> bytes:
    buf = io.BytesIO()
    doc = Document()
    doc.add_paragraph(text)
    doc.save(buf)
    return buf.getvalue()


async def _wait_ready(client: AsyncClient, base: str, headers: dict, expected: int) -> list[dict]:
    docs: list[dict] = []
    for _ in range(50):
        resp = await client.get(f"{base}/documents", headers=headers)
        assert resp.status_code == 200, resp.text
        docs = resp.json()
        statuses = {d["status"] for d in docs}
        assert "failed" not in statuses, resp.text
        if len(docs) >= expected and statuses == {"ready"}:
            return docs
        await asyncio.sleep(0.2)
    raise AssertionError(f"documents not ready: {[d['status'] for d in docs]}")


async def _search(client: AsyncClient, base: str, headers: dict, query: str, k: int = 5) -> list[dict]:
    resp = await client.post(f"{base}/search", headers=headers, json={"query": query, "k": k})
    assert resp.status_code == 200, resp.text
    return resp.json()["results"]


@pytest.mark.asyncio
async def test_knowledge_journey(client: AsyncClient, pgvector_store):
    from apex.storage.pgvector_store import PgVectorStore

    assert isinstance(pgvector_store.store, PgVectorStore)

    suffix = uuid.uuid4().hex[:8]
    token = await register_and_login(client, f"kj-{suffix}@test.example", "Test1234!", f"KJ-{suffix}")
    headers = {"Authorization": f"Bearer {token}"}

    kb = await client.post("/api/v1/knowledge/knowledge-bases", headers=headers, json={"name": "kj-kb"})
    assert kb.status_code == 201, kb.text
    kb_id = kb.json()["id"]
    base = f"/api/v1/knowledge/knowledge-bases/{kb_id}"

    up = await client.post(f"{base}/documents", headers=headers, json={"documents": TEXT_DOCS})
    assert up.status_code == 201, up.text

    files = await client.post(
        f"{base}/documents/upload-files",
        headers=headers,
        files=[
            ("files", ("manual.pdf", make_pdf(PDF_PHRASE), "application/pdf")),
            ("files", ("handbook.docx", make_docx(DOCX_PHRASE), DOCX_MIME)),
        ],
    )
    assert files.status_code == 201, files.text

    docs = await _wait_ready(client, base, headers, expected=5)
    assert {d["source"] for d in docs} == {
        "north.txt", "south.txt", "east.txt", "manual.pdf", "handbook.docx"
    }

    # The three text chunks share most words; the exact phrase is in exactly one of them.
    ranked = await _search(client, base, headers, TEXT_PHRASE)
    assert len(ranked) >= 3
    assert TEXT_PHRASE in ranked[0]["content"]
    assert ranked[0]["metadata"].get("source") == "south.txt"
    assert all(TEXT_PHRASE not in r["content"] for r in ranked[1:])

    for phrase in (PDF_PHRASE, DOCX_PHRASE):
        results = await _search(client, base, headers, phrase)
        assert results, f"no results for {phrase!r}"
        assert phrase in results[0]["content"]

    # Delete one document: others still come back, nothing from the deleted one does.
    target = next(d for d in docs if d["source"] == "south.txt")
    deleted = await client.delete(f"{base}/documents/{target['id']}", headers=headers)
    assert deleted.status_code == 204, deleted.text

    after = await _search(client, base, headers, TEXT_PHRASE)
    assert {r["metadata"].get("source") for r in after} >= {"north.txt", "east.txt"}
    for r in after:
        assert TEXT_PHRASE not in r["content"]
        assert r["metadata"].get("source") != "south.txt"
        assert r["metadata"].get("document_id", "") != target["id"]
    remaining = await client.get(f"{base}/documents", headers=headers)
    assert target["id"] not in {d["id"] for d in remaining.json()}

    # Delete the KB: API 404s, and its vectors are gone from the store itself.
    assert (await client.delete(base, headers=headers)).status_code == 204
    assert (await client.get(base, headers=headers)).status_code == 404
    assert (await client.get(f"{base}/documents", headers=headers)).status_code == 404
    assert (
        await client.post(f"{base}/search", headers=headers, json={"query": TEXT_PHRASE, "k": 5})
    ).status_code == 404

    from apex.ml.rag.fake_embeddings import fake_embedding

    leftovers = await pgvector_store.search_with_score(
        fake_embedding(TEXT_PHRASE), k=1000, knowledge_base_id=uuid.UUID(kb_id)
    )
    assert leftovers == []
    unfiltered = await pgvector_store.search_with_score(fake_embedding(TEXT_PHRASE), k=1000)
    assert all(d.metadata.get("knowledge_base_id") != kb_id for d, _ in unfiltered)
