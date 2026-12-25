"""Embed finalize: transient errors retry, permanent ones fail, retries do not duplicate vectors."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import httpx
import pytest

from apex.ml.rag.openai_compatible_embeddings import EmbeddingDimensionError
from apex.rag import MemoryVectorStore
from apex.services.knowledge_service import KnowledgeService
from apex.storage.vector_store import ApexVectorStore


def _rows(kb_id, n=2):
    return [
        SimpleNamespace(
            id=uuid4(), knowledge_base_id=kb_id, status="processing", content=f"c{i}",
            chunk_index=i, meta_data={}, created_at=datetime(2024, 1, 1, 0, 0, i, tzinfo=timezone.utc),
        )
        for i in range(n)
    ]


def _service(kb_id, rows, embedder, store=None, kb_exists=True):
    doc_repo = MagicMock()
    doc_repo.get_by_ids = AsyncMock(return_value=rows)
    doc_repo.update = AsyncMock()
    kb_repo = MagicMock()
    kb_repo.get = AsyncMock(return_value=SimpleNamespace(id=kb_id) if kb_exists else None)
    service = KnowledgeService(
        knowledge_base_repo=kb_repo,
        document_repo=doc_repo,
        vector_store=store or ApexVectorStore(MemoryVectorStore()),
        embedding_service=embedder,
        tool_repo=MagicMock(),
    )
    return service, doc_repo


def _embedder(error=None):
    emb = MagicMock()
    emb.embed_documents = AsyncMock(
        side_effect=error, return_value=[[1.0, 0.0], [0.0, 1.0]]
    )
    return emb


def _http_error(status):
    request = httpx.Request("POST", "http://tei.internal:8080/v1/embeddings")
    return httpx.HTTPStatusError("x", request=request, response=httpx.Response(status, request=request))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [httpx.ConnectError("http://tei.internal:8080"), httpx.ReadTimeout("t"), _http_error(503), _http_error(429)],
)
async def test_transient_error_raises_for_job_retry(error) -> None:
    kb = uuid4()
    service, repo = _service(kb, _rows(kb), _embedder(error))
    with pytest.raises(type(error)):
        await service.finalize_embeddings_for_documents(kb, [uuid4()], final_attempt=False)
    repo.update.assert_not_awaited()


@pytest.mark.asyncio
async def test_transient_error_on_final_attempt_marks_failed_with_generic_message() -> None:
    kb = uuid4()
    service, repo = _service(kb, _rows(kb), _embedder(httpx.ConnectError("http://tei.internal:8080")))
    await service.finalize_embeddings_for_documents(kb, [uuid4()], final_attempt=True)
    assert repo.update.await_count == 2
    for call in repo.update.await_args_list:
        assert call.kwargs["status"] == "failed"
        assert "tei.internal" not in call.kwargs["status_message"]


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [_http_error(400), EmbeddingDimensionError("bad"), ValueError("x")])
async def test_permanent_error_fails_immediately(error) -> None:
    kb = uuid4()
    service, repo = _service(kb, _rows(kb), _embedder(error))
    await service.finalize_embeddings_for_documents(kb, [uuid4()], final_attempt=False)
    assert {c.kwargs["status"] for c in repo.update.await_args_list} == {"failed"}


@pytest.mark.asyncio
async def test_missing_knowledge_base_marks_documents_failed() -> None:
    kb = uuid4()
    service, repo = _service(kb, _rows(kb), _embedder(), kb_exists=False)
    await service.finalize_embeddings_for_documents(kb, [uuid4()], final_attempt=False)
    assert {c.kwargs["status"] for c in repo.update.await_args_list} == {"failed"}


@pytest.mark.asyncio
async def test_retry_after_partial_write_does_not_duplicate_vectors() -> None:
    kb = uuid4()
    rows = _rows(kb)
    backend = MemoryVectorStore()
    store = ApexVectorStore(backend)
    first, repo1 = _service(kb, rows, _embedder(), store)
    await first.finalize_embeddings_for_documents(kb, [r.id for r in rows])
    ids_first = set(backend._documents)
    # crash before the job session committed: rows are still "processing", vectors are written
    second, _ = _service(kb, rows, _embedder(), store)
    await second.finalize_embeddings_for_documents(kb, [r.id for r in rows])
    assert len(ids_first) == 2
    assert set(backend._documents) == ids_first
