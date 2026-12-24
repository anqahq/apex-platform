"""Deterministic hash-based embeddings for tests (no model download)."""

import hashlib
import math
import re
from typing import Any

FAKE_EMBEDDING_DIM = 384


def fake_embedding(text: str, dim: int = FAKE_EMBEDDING_DIM) -> list[float]:
    """Unit-norm bag-of-words hash vector: texts sharing words are close in cosine space."""
    vec = [0.0] * dim
    for token in re.findall(r"\w+", text.lower()):
        digest = hashlib.sha256(token.encode()).digest()
        vec[int.from_bytes(digest[:4], "big") % dim] += 1.0
    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0.0:
        vec[0] = 1.0
        return vec
    return [v / norm for v in vec]


class FakeEmbeddingModel:
    """Stand-in for conduit's EmbeddingModel (what retrievers call)."""

    async def embed_query(self, text: str) -> list[float]:
        return fake_embedding(text)

    async def embed_texts(
        self, texts: list[str], *, batch_size: int | None = None
    ) -> list[list[float]]:
        return [fake_embedding(t) for t in texts]


class FakeEmbeddingService:
    """Drop-in for EmbeddingService with deterministic 384-dim vectors."""

    def __init__(self) -> None:
        self.embedding_model = FakeEmbeddingModel()

    async def embed(self, texts: str | list[str]) -> dict[str, Any]:
        items = [texts] if isinstance(texts, str) else texts
        return {"embeddings": [fake_embedding(t) for t in items]}

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [fake_embedding(t) for t in texts]
