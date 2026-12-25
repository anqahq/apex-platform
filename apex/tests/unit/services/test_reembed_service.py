"""Query prefix applies to queries only; re-embed resets rows before embedding."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from apex.cli.reembed import parse_args
from apex.ml.rag.embeddings import EmbeddingService
from apex.services import reembed_service


class _Recorder:
    def __init__(self) -> None:
        self.seen: list[str | list[str]] = []

    async def embed(self, texts, options=None):
        self.seen.append(texts)
        items = [texts] if isinstance(texts, str) else texts
        return {"embeddings": [[0.0] * 3 for _ in items]}


async def test_query_prefix_only_on_queries() -> None:
    rec = _Recorder()
    svc = EmbeddingService(provider=rec, query_prefix="Q: ")
    await svc.embedding_model.embed_query("hello")
    await svc.embed_documents(["doc"])
    assert rec.seen == ["Q: hello", ["doc"]]


def test_cli_requires_target() -> None:
    kb = uuid4()
    assert parse_args(["--kb", str(kb)]).kb == kb
    assert parse_args(["--all"]).all is True


async def test_reembed_deletes_vectors_and_resets_before_embedding() -> None:
    kb = uuid4()
    docs = [SimpleNamespace(id=uuid4(), vector_id=f"v{i}", status="failed") for i in range(2)]
    events: list[str] = []
    doc_repo = MagicMock()
    doc_repo.get_by_knowledge_base = AsyncMock(side_effect=[docs, []])
    doc_repo.update = AsyncMock(side_effect=lambda *a, **k: events.append(f"update:{k['status']}"))
    doc_repo.get_by_ids = AsyncMock(return_value=docs)
    vs = MagicMock()
    vs.delete_documents = AsyncMock(side_effect=lambda *a: events.append("delete"))
    session = MagicMock()
    session.commit = AsyncMock(side_effect=lambda: events.append("commit"))
    service = MagicMock()
    service.finalize_embeddings_for_documents = AsyncMock(side_effect=lambda *a: events.append("embed"))

    with (
        patch.object(reembed_service, "DocumentRepository", return_value=doc_repo),
        patch.object(reembed_service, "KnowledgeBaseRepository"),
        patch.object(reembed_service, "ToolRepository"),
        patch.object(reembed_service, "KnowledgeService", return_value=service),
    ):
        result = await reembed_service.reembed_knowledge_base(session, kb, vs, MagicMock())

    vs.delete_documents.assert_awaited_once_with(["v0", "v1"], kb)
    assert events == ["delete", "update:processing", "update:processing", "commit", "embed", "commit"]
    assert result == {"chunks": 2, "ready": 0}
