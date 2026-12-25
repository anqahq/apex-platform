import json

import pytest

from apex.evals.retrieval.rag_modes import is_yes, summarize_mode
from apex.rag import Document, RetrievalResult
from apex.services.rag_tool_service import (
    KnowledgeBaseSearchParams,
    RAGToolService,
    passages_payload,
    resolve_rag_mode,
)


class _Retriever:
    async def retrieve(self, query, *, k=5, metadata_filters=None):
        return [RetrievalResult(Document(content="c", metadata={"source": "a.md", "chunk_index": "2"}), 0.5)]


class _Chain:
    retriever = _Retriever()
    k = 3

    async def __call__(self, *a, **kw):
        raise AssertionError("generation must not run in retrieve mode")


def test_resolve_rag_mode():
    assert resolve_rag_mode(None) == "generate"
    assert resolve_rag_mode({"rag_mode": "retrieve"}) == "retrieve"
    with pytest.raises(ValueError):
        resolve_rag_mode({"rag_mode": "x"})


def test_passages_payload():
    out = json.loads(passages_payload(asyncio_run_results()))
    assert out["passages"][0] == {"document": "a.md", "chunk_id": "2", "score": 0.5, "content": "c"}


def asyncio_run_results():
    return [RetrievalResult(Document(content="c", metadata={"source": "a.md", "chunk_index": "2"}), 0.5)]


@pytest.mark.asyncio
async def test_retrieve_mode_skips_generation():
    fn = await RAGToolService(None, None).create_rag_tool_function(_Chain(), "kb", None, "retrieve")  # type: ignore[arg-type]
    out = json.loads(await fn(KnowledgeBaseSearchParams(query="q")))
    assert out["passages"][0]["document"] == "a.md"


def test_summarize_mode():
    r = summarize_mode("retrieve", [True, False], [1.0, 3.0], 10)
    assert (r.accuracy, r.mean_latency_s, r.total_tokens) == (0.5, 2.0, 10)
    assert is_yes(" yes.") and not is_yes("NO")
