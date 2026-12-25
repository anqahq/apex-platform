"""Knowledge-base scope must not be overridable by LLM-provided metadata filters."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from apex.storage.vector_store import ApexVectorStore


def _backend(hybrid: bool = False) -> AsyncMock:
    backend = AsyncMock()
    backend.similarity_search_with_score.return_value = []
    if hybrid:
        backend.hybrid_search_with_score.return_value = []
    else:
        del backend.hybrid_search_with_score
    return backend


EVIL = {"knowledge_base_id": "other-kb", "organization_id": "x", "document_id": "y", "topic": "a"}


@pytest.mark.asyncio
async def test_vector_search_scope_wins_over_filters() -> None:
    kb = uuid4()
    backend = _backend()
    await ApexVectorStore(backend, search_mode="vector").search_with_score(
        [0.1], k=3, knowledge_base_id=kb, metadata_filters=dict(EVIL)
    )
    assert backend.similarity_search_with_score.await_args.kwargs["filter"] == {
        "topic": "a",
        "knowledge_base_id": str(kb),
    }


@pytest.mark.asyncio
async def test_hybrid_single_kb_scope_wins() -> None:
    kb = uuid4()
    backend = _backend(hybrid=True)
    await ApexVectorStore(backend, search_mode="hybrid").search_with_score(
        [0.1], k=3, knowledge_base_id=kb, metadata_filters=dict(EVIL), query_text="q"
    )
    assert backend.hybrid_search_with_score.await_args.kwargs["filters"] == [
        {"topic": "a", "knowledge_base_id": str(kb)}
    ]


@pytest.mark.asyncio
async def test_hybrid_multi_kb_scope_wins() -> None:
    kb1, kb2 = uuid4(), uuid4()
    backend = _backend(hybrid=True)
    await ApexVectorStore(backend, search_mode="hybrid").search_with_score_for_knowledge_bases(
        [0.1], k=3, knowledge_base_ids=[kb1, kb2], metadata_filters=dict(EVIL), query_text="q"
    )
    assert backend.hybrid_search_with_score.await_args.kwargs["filters"] == [
        {"topic": "a", "knowledge_base_id": str(kb1)},
        {"topic": "a", "knowledge_base_id": str(kb2)},
    ]


@pytest.mark.asyncio
async def test_multi_kb_vector_scope_wins() -> None:
    kb1, kb2 = uuid4(), uuid4()
    backend = _backend()
    await ApexVectorStore(backend, search_mode="vector").search_with_score_for_knowledge_bases(
        [0.1], k=3, knowledge_base_ids=[kb1, kb2], metadata_filters=dict(EVIL)
    )
    seen = [c.kwargs["filter"]["knowledge_base_id"] for c in backend.similarity_search_with_score.await_args_list]
    assert seen == [str(kb1), str(kb2)]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["vector", "hybrid"])
async def test_empty_scope_raises(mode: str) -> None:
    store = ApexVectorStore(_backend(hybrid=True), search_mode=mode)
    with pytest.raises(ValueError):
        await store.search_with_score([0.1], k=3, query_text="q")
    with pytest.raises(ValueError):
        await store.search_with_score_for_knowledge_bases(
            [0.1], k=3, knowledge_base_ids=[], query_text="q"
        )
