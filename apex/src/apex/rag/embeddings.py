"""Embedding protocol and the query/document wrapper retrievers call."""

from __future__ import annotations

from typing import Any, Protocol


class Embeddable(Protocol):
    """Anything that turns text(s) into ``{"embeddings": [[...], ...]}``."""

    async def embed(
        self, texts: str | list[str], options: dict[str, Any] | None = None
    ) -> dict[str, Any]: ...


class EmbeddingModel:
    """Wraps an ``Embeddable`` with query/document helpers."""

    def __init__(self, embeddable: Embeddable, query_prefix: str = "") -> None:
        self.embeddable = embeddable
        self.query_prefix = query_prefix

    async def embed_texts(
        self, texts: list[str], *, batch_size: int | None = None
    ) -> list[list[float]]:
        if not texts:
            return []
        batches = [texts] if batch_size is None else [
            texts[i : i + batch_size] for i in range(0, len(texts), batch_size)
        ]
        out: list[list[float]] = []
        for batch in batches:
            result = await self.embeddable.embed(batch)
            embeddings = result.get("embeddings", [])
            if not embeddings:
                raise ValueError("Embedding model did not return 'embeddings' key")
            if batch_size is None and not all(isinstance(e, list) for e in embeddings):
                raise ValueError("Embeddings must be a list of lists")
            out.extend(embeddings)
        return out

    async def embed_query(self, text: str) -> list[float]:
        result = await self.embeddable.embed(f"{self.query_prefix}{text}")
        embeddings = result.get("embeddings", [])
        if not embeddings:
            raise ValueError("Embedding model did not return 'embeddings' key")
        first = embeddings[0]
        return first if isinstance(first, list) else embeddings

    async def embed_documents(self, documents: list[str]) -> list[list[float]]:
        return await self.embed_texts(documents)
