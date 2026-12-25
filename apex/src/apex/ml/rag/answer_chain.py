"""Retrieve passages, then generate an answer with exactly one runtime model call."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from conduit.rag.retriever import RetrievalResult, Retriever

from apex.runtime import ChatMessage, ModelClient

DEFAULT_TEMPLATE = (
    "Use the following context to answer the question. "
    "If you cannot answer based on the context, say so.\n\n"
    "Context:\n{context}\n\nQuestion: {question}\n\nAnswer:"
)


def format_context(results: list[RetrievalResult]) -> str:
    """Numbered passages separated by rules; a placeholder when nothing was retrieved."""
    if not results:
        return "No relevant context found."
    return "\n\n---\n\n".join(f"[{i}] {r.document.content}" for i, r in enumerate(results, 1))


class AnswerChain:
    """Callable chain: retrieve ``k`` passages, fill the template, one ``client.complete`` call."""

    def __init__(
        self,
        *,
        client: ModelClient,
        retriever: Retriever,
        template: str = DEFAULT_TEMPLATE,
        k: int = 5,
        context_formatter: Callable[[list[RetrievalResult]], str] = format_context,
    ) -> None:
        self.client = client
        self.retriever = retriever
        self.template = template
        self.k = k
        self.context_formatter = context_formatter

    async def __call__(
        self, question: str, *, pre_filters: dict | None = None
    ) -> dict[str, Any]:
        results = await self.retriever.retrieve(question, k=self.k, metadata_filters=pre_filters)
        prompt = self.template.format(context=self.context_formatter(results), question=question)
        completion = await self.client.complete([ChatMessage(role="user", content=prompt)])
        return {
            "answer": completion.text,
            "sources": [r.document for r in results],
            "usage": completion.usage,
            "scores": [r.score for r in results],
        }
