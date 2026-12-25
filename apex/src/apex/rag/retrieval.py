"""Retrievers and the retrieve-then-format step of the RAG chain."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from apex.rag.document import Document
from apex.rag.stores import VectorStore


class QueryEmbedder(Protocol):
    async def embed_query(self, text: str) -> list[float]: ...


DEFAULT_TEMPLATE = (
    "Use the following context to answer the question. "
    "If you cannot answer based on the context, say so.\n\n"
    "Context:\n{context}\n\nQuestion: {question}\n\nAnswer:"
)


@dataclass(frozen=True)
class RetrievalResult:
    document: Document
    score: float = 0.0


class Retriever(Protocol):
    async def retrieve(
        self, query: str, *, k: int = 5, metadata_filters: dict[str, Any] | None = None
    ) -> list[RetrievalResult]: ...


class VectorRetriever:
    """Embeds the query and searches a vector store."""

    def __init__(self, store: VectorStore, embedding_model: QueryEmbedder) -> None:
        self.store = store
        self.embedding_model = embedding_model

    async def retrieve(
        self, query: str, *, k: int = 5, metadata_filters: dict[str, Any] | None = None
    ) -> list[RetrievalResult]:
        embedding = await self.embedding_model.embed_query(query)
        results = await self.store.similarity_search_with_score(embedding, k=k)
        return [RetrievalResult(document=doc, score=score) for doc, score in results]


def format_context(results: list[RetrievalResult]) -> str:
    """Numbered passages separated by rules; a placeholder when nothing was retrieved."""
    if not results:
        return "No relevant context found."
    return "\n\n---\n\n".join(f"[{i}] {r.document.content}" for i, r in enumerate(results, 1))


def build_prompt(template: str, results: list[RetrievalResult], question: str) -> str:
    return template.format(context=format_context(results), question=question)
