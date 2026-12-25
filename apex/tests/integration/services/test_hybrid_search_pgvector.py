"""Hybrid (full-text + vector, RRF) search against a real PgVectorStore.

Builds the store explicitly, so the SQL runs even when VECTOR_STORE_TYPE=memory.
"""

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from apex.ml.rag.fake_embeddings import fake_embedding
from apex.rag import Document
from apex.storage.pgvector_store import PgVectorStore
from apex.storage.vector_store import ApexVectorStore

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)

PHRASE = "the southern region reported falling revenue"
TEXTS = {
    "north": "Quarterly report: the northern region reported steady revenue growth.",
    "south": f"Quarterly report: {PHRASE}.",
    "east": "Quarterly report: the eastern region reported steady revenue growth.",
    "code": "Part number XJ-4471-B ships in blue crates.",
}


@pytest_asyncio.fixture
async def store():
    from apex.core.config import settings

    backend = PgVectorStore(
        settings.database_url,
        table_name=settings.vector_embeddings_table,
        embedding_dimension=settings.embedding_dimension,
    )
    yield ApexVectorStore(backend, search_mode="hybrid"), backend
    await backend.close()


async def _add(apex_store: ApexVectorStore, kb: uuid.UUID, texts: dict[str, str]) -> list[str]:
    docs = [Document(content=t, metadata={"source": name}) for name, t in texts.items()]
    return await apex_store.add_documents(
        docs, [fake_embedding(d.content) for d in docs], knowledge_base_id=kb
    )


async def _search(apex_store, query, **kw):
    return await apex_store.search_with_score(
        fake_embedding(query), k=kw.pop("k", 5), query_text=query, **kw
    )


async def test_hybrid_contract_phrase_first_delete_and_isolation(store):
    apex_store, backend = store
    kb_a, kb_b = uuid.uuid4(), uuid.uuid4()
    ids_a = await _add(apex_store, kb_a, TEXTS)
    ids_b = await _add(apex_store, kb_b, {"other": f"Archive memo: {PHRASE}."})
    try:
        ranked = await _search(apex_store, PHRASE, knowledge_base_id=kb_a)
        assert ranked[0][0].metadata["source"] == "south"
        assert all(d.metadata["knowledge_base_id"] == str(kb_a) for d, _ in ranked)
        assert all("Archive memo" not in d.content for d, _ in ranked)

        codes = await _search(apex_store, "XJ-4471-B", knowledge_base_id=kb_a)
        assert codes[0][0].metadata["source"] == "code"

        filtered = await _search(
            apex_store, PHRASE, knowledge_base_id=kb_a, metadata_filters={"source": "north"}
        )
        assert [d.metadata["source"] for d, _ in filtered] == ["north"]

        multi = await apex_store.search_with_score_for_knowledge_bases(
            fake_embedding(PHRASE), k=10, knowledge_base_ids=[kb_a, kb_b], query_text=PHRASE
        )
        assert {d.metadata["knowledge_base_id"] for d, _ in multi} == {str(kb_a), str(kb_b)}

        await apex_store.delete_documents([ids_a[1]])
        after = await _search(apex_store, PHRASE, knowledge_base_id=kb_a)
        assert all(d.metadata["source"] != "south" for d, _ in after)
        assert all(PHRASE not in d.content for d, _ in after)
    finally:
        await backend.delete(ids_a + ids_b)


async def test_full_text_column_and_index_exist(store):
    _, backend = store
    async with backend._session_factory() as session:
        col = await session.execute(
            text(
                "SELECT is_generated FROM information_schema.columns "
                "WHERE table_name = 'vector_embeddings' AND column_name = 'content_tsv'"
            )
        )
        idx = await session.execute(
            text(
                "SELECT indexdef FROM pg_indexes "
                "WHERE indexname = 'ix_vector_embeddings_content_tsv'"
            )
        )
    assert col.scalar_one() == "ALWAYS"
    assert "gin" in idx.scalar_one().lower()
