"""Retrieve passages, then generate an answer with exactly one runtime model call."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from apex.rag import DEFAULT_TEMPLATE, RetrievalResult, Retriever, format_context
from apex.runtime import ChatMessage, ModelClient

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
