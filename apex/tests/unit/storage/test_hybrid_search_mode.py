import logging
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from apex.rag import Document, MemoryVectorStore
from apex.storage import vector_store as vs
from apex.storage.vector_store import ApexVectorStore


class HybridBackend:
    def __init__(self) -> None:
        self.hybrid_search_with_score = AsyncMock(return_value=[(Document(content="h"), 0.1)])
        self.similarity_search_with_score = AsyncMock(return_value=[(Document(content="v"), 0.9)])


@pytest.mark.asyncio
async def test_vector_mode_never_uses_hybrid():
    backend = HybridBackend()
    out = await ApexVectorStore(backend, search_mode="vector").search_with_score(
        [0.1], query_text="q", knowledge_base_id=uuid4()
    )
    assert out[0][0].content == "v"
    backend.hybrid_search_with_score.assert_not_awaited()


@pytest.mark.asyncio
async def test_hybrid_mode_passes_scope_and_text():
    backend = HybridBackend()
    kb = uuid4()
    out = await ApexVectorStore(backend, search_mode="hybrid").search_with_score(
        [0.1], k=3, knowledge_base_id=kb, metadata_filters={"source": "a"}, query_text="q"
    )
    assert out[0][0].content == "h"
    backend.hybrid_search_with_score.assert_awaited_once_with(
        [0.1], "q", k=3, filters=[{"knowledge_base_id": str(kb), "source": "a"}]
    )


@pytest.mark.asyncio
async def test_hybrid_multi_kb_ors_filters():
    backend = HybridBackend()
    kb1, kb2 = uuid4(), uuid4()
    await ApexVectorStore(backend, search_mode="hybrid").search_with_score_for_knowledge_bases(
        [0.1], k=3, knowledge_base_ids=[kb1, kb2], query_text="q"
    )
    filters = backend.hybrid_search_with_score.await_args.kwargs["filters"]
    assert filters == [{"knowledge_base_id": str(kb1)}, {"knowledge_base_id": str(kb2)}]


@pytest.mark.asyncio
async def test_memory_store_falls_back_to_vector_and_logs_once(caplog):
    vs._warn_hybrid_unsupported.cache_clear()
    store = ApexVectorStore(MemoryVectorStore(), search_mode="hybrid")
    kb = uuid4()
    await store.add_documents([Document(content="x")], [[1.0, 0.0]], knowledge_base_id=kb)
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            out = await store.search_with_score(
                [1.0, 0.0], query_text="x", knowledge_base_id=kb
            )
    assert out[0][0].content == "x"
    assert sum("hybrid" in r.message for r in caplog.records) == 1
