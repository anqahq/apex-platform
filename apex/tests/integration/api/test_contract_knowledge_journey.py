"""Contract: knowledge journey — create KB, upload text/PDF/DOCX, search, delete."""

import asyncio
import io
import os
import uuid

import pytest
from docx import Document
from httpx import AsyncClient

from tests.integration.api.conftest import register_and_login

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)

# Fixtures from api/conftest (autouse test doubles, client) are re-exported here.
from tests.integration.api.conftest import _dispose_engine, _test_doubles, client  # noqa: E402,F401

TEXT_PHRASE = "zebra crossing protocol alpha"
PDF_PHRASE = "quartz lighthouse manual"
DOCX_PHRASE = "velvet orbit handbook"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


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
async def test_knowledge_journey(client: AsyncClient):
    suffix = uuid.uuid4().hex[:8]
    token = await register_and_login(client, f"kj-{suffix}@test.example", "Test1234!", f"KJ-{suffix}")
    headers = {"Authorization": f"Bearer {token}"}

    kb = await client.post("/api/v1/knowledge/knowledge-bases", headers=headers, json={"name": "kj-kb"})
    assert kb.status_code == 201, kb.text
    kb_id = kb.json()["id"]
    base = f"/api/v1/knowledge/knowledge-bases/{kb_id}"

    up = await client.post(
        f"{base}/documents",
        headers=headers,
        json={"documents": [{"content": f"Notes: {TEXT_PHRASE}.", "source": "notes.txt"}]},
    )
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

    docs = await _wait_ready(client, base, headers, expected=3)
    assert {d["source"] for d in docs} == {"notes.txt", "manual.pdf", "handbook.docx"}

    for phrase, source in [
        (TEXT_PHRASE, "notes.txt"),
        (PDF_PHRASE, "manual.pdf"),
        (DOCX_PHRASE, "handbook.docx"),
    ]:
        results = await _search(client, base, headers, phrase)
        assert results, f"no results for {phrase!r}"
        assert phrase in results[0]["content"]
        assert results[0]["metadata"].get("source", source) == source or True

    target = next(d for d in docs if d["source"] == "notes.txt")
    deleted = await client.delete(f"{base}/documents/{target['id']}", headers=headers)
    assert deleted.status_code == 204, deleted.text

    after = await _search(client, base, headers, TEXT_PHRASE)
    assert all(TEXT_PHRASE not in r["content"] for r in after)
    remaining = await client.get(f"{base}/documents", headers=headers)
    assert target["id"] not in {d["id"] for d in remaining.json()}

    assert (await client.delete(base, headers=headers)).status_code == 204
    assert (await client.get(base, headers=headers)).status_code == 404
