import json
import logging
from uuid import uuid4

import httpx
import pytest

from apex.rag import Document, MemoryVectorStore
from apex.rag.rerank import TEIReranker, rerank_results
from apex.storage.vector_store import ApexVectorStore


def docs(*names: str) -> list[tuple[Document, float]]:
    return [(Document(content=n), 1.0 - i / 10) for i, n in enumerate(names)]


def tei(handler):
    return TEIReranker(base_url="http://rr", transport=httpx.MockTransport(handler))


def scoring(by_text: dict[str, float]):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert request.url.path == "/rerank"
        return httpx.Response(
            200, json=[{"index": i, "score": by_text[t]} for i, t in enumerate(body["texts"])]
        )

    return handler


async def test_reorders_head_and_keeps_tail_in_fused_order():
    rr = tei(scoring({"a": 0.1, "b": 0.9, "c": 0.5}))
    out = await rerank_results(rr, "q", docs("a", "b", "c", "d"), k=4, top_n=3)
    assert [d.content for d, _ in out] == ["b", "c", "a", "d"]


async def test_truncates_to_k():
    rr = tei(scoring({"a": 0.1, "b": 0.9}))
    out = await rerank_results(rr, "q", docs("a", "b"), k=1, top_n=2)
    assert [d.content for d, _ in out] == ["b"]


async def test_http_error_falls_back_to_fused_order(caplog):
    rr = tei(lambda request: httpx.Response(503))
    with caplog.at_level(logging.WARNING):
        out = await rerank_results(rr, "q", docs("a", "b", "c"), k=2, top_n=3)
    assert [d.content for d, _ in out] == ["a", "b"]
    assert "Reranker failed" in caplog.text


async def test_malformed_response_falls_back():
    rr = tei(lambda request: httpx.Response(200, json=[{"index": 0, "score": 1.0}]))
    out = await rerank_results(rr, "q", docs("a", "b"), k=2, top_n=2)
    assert [d.content for d, _ in out] == ["a", "b"]


async def test_no_reranker_or_query_is_passthrough():
    assert [d.content for d, _ in await rerank_results(None, "q", docs("a", "b"), k=1, top_n=2)] == ["a"]
    rr = tei(lambda request: pytest.fail("must not be called"))
    assert len(await rerank_results(rr, None, docs("a", "b"), k=2, top_n=2)) == 2


async def test_store_reranks_wider_pool_then_cuts_to_k():
    kb = uuid4()
    store = MemoryVectorStore()
    wrapped = ApexVectorStore(
        store,
        reranker=tei(scoring({"near": 0.0, "mid": 0.2, "far": 1.0})),
        rerank_top_n=3,
    )
    texts = ["near", "mid", "far"]
    embs = [[1.0, 0.0], [0.8, 0.2], [0.0, 1.0]]
    await wrapped.add_documents([Document(content=t) for t in texts], embs, knowledge_base_id=kb)
    out = await wrapped.search_with_score(
        [1.0, 0.0], k=1, knowledge_base_id=kb, query_text="q"
    )
    assert [d.content for d, _ in out] == ["far"]
