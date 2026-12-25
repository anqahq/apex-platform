"""Tests for multi–knowledge-base vector search merge."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from apex.rag import Document

from apex.storage.vector_store import ApexVectorStore


@pytest.mark.asyncio
async def test_search_with_score_for_knowledge_bases_merges_top_k() -> None:
    kb1 = uuid4()
    kb2 = uuid4()
    d_high = Document(content="best", metadata={})
    d_mid = Document(content="mid", metadata={})
    d_low = Document(content="low", metadata={})

    mock_backend = object()
    store = ApexVectorStore(mock_backend)
    store._search_with_score = AsyncMock(
        side_effect=[
            [(d_mid, 0.7), (d_low, 0.5)],
            [(d_high, 0.95)],
        ]
    )

    qe = [0.1] * 8
    out = await store.search_with_score_for_knowledge_bases(
        qe, k=2, knowledge_base_ids=[kb1, kb2]
    )
    assert len(out) == 2
    assert out[0][0].content == "best"
    assert out[1][0].content == "mid"
    assert store._search_with_score.await_count == 2


@pytest.mark.asyncio
async def test_search_with_score_for_knowledge_bases_single_delegates() -> None:
    kb = uuid4()
    d1 = Document(content="only", metadata={})
    mock_backend = object()
    store = ApexVectorStore(mock_backend)
    store._search_with_score = AsyncMock(return_value=[(d1, 0.9)])

    qe = [0.2] * 8
    out = await store.search_with_score_for_knowledge_bases(
        qe, k=5, knowledge_base_ids=[kb]
    )
    assert len(out) == 1
    assert out[0][0].content == "only"
    store._search_with_score.assert_awaited_once_with(
        qe, k=5, knowledge_base_id=kb, metadata_filters=None, query_text=None
    )
