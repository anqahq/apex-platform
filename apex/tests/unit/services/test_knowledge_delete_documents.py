"""delete_documents: one ownership query, one vector delete, one DB delete."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from apex.core.exceptions import NotFoundError
from apex.services.knowledge_service import KnowledgeService


def _setup(docs):
    doc_repo = MagicMock()
    doc_repo.get_by_ids = AsyncMock(return_value=docs)
    doc_repo.get = AsyncMock()
    doc_repo.delete = AsyncMock()
    doc_repo.delete_by_ids = AsyncMock()
    vs = MagicMock()
    vs.delete_documents = AsyncMock()
    svc = KnowledgeService(MagicMock(), doc_repo, vs, MagicMock(), MagicMock())
    return svc, doc_repo, vs


async def test_delete_documents_issues_constant_queries() -> None:
    kb = uuid4()
    docs = [SimpleNamespace(id=uuid4(), knowledge_base_id=kb, vector_id=f"v{i}") for i in range(5)]
    docs.append(SimpleNamespace(id=uuid4(), knowledge_base_id=kb, vector_id=None))
    svc, doc_repo, vs = _setup(docs)
    ids = [d.id for d in docs]

    await svc.delete_documents(kb, ids)

    doc_repo.get_by_ids.assert_awaited_once_with(ids)
    doc_repo.get.assert_not_awaited()
    doc_repo.delete.assert_not_awaited()
    vs.delete_documents.assert_awaited_once_with([f"v{i}" for i in range(5)], kb)
    doc_repo.delete_by_ids.assert_awaited_once_with(ids)


async def test_delete_documents_foreign_or_missing_deletes_nothing() -> None:
    kb = uuid4()
    mine = SimpleNamespace(id=uuid4(), knowledge_base_id=kb, vector_id="v")
    other = SimpleNamespace(id=uuid4(), knowledge_base_id=uuid4(), vector_id="w")
    svc, doc_repo, vs = _setup([mine, other])

    with pytest.raises(NotFoundError):
        await svc.delete_documents(kb, [mine.id, other.id])

    vs.delete_documents.assert_not_awaited()
    doc_repo.delete_by_ids.assert_not_awaited()


async def test_delete_documents_dedupes_duplicate_ids() -> None:
    kb = uuid4()
    docs = [SimpleNamespace(id=uuid4(), knowledge_base_id=kb, vector_id=f"v{i}") for i in range(2)]
    svc, doc_repo, vs = _setup(docs)
    a, b = docs[0].id, docs[1].id

    await svc.delete_documents(kb, [a, b, a, b, a])

    doc_repo.get_by_ids.assert_awaited_once_with([a, b])
    vs.delete_documents.assert_awaited_once_with(["v0", "v1"], kb)
    doc_repo.delete_by_ids.assert_awaited_once_with([a, b])
