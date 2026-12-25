"""Vector store protocol and the in-memory implementation (VECTOR_STORE_TYPE=memory)."""

from __future__ import annotations

import uuid
from typing import Protocol

import numpy as np

from apex.rag.document import Document


class VectorStore(Protocol):
    async def add_documents(
        self,
        documents: list[Document],
        embeddings: list[list[float]],
        *,
        ids: list[str] | None = None,
    ) -> list[str]: ...

    async def similarity_search(
        self, query_embedding: list[float], *, k: int = 5, filter: dict[str, str] | None = None
    ) -> list[Document]: ...

    async def similarity_search_with_score(
        self, query_embedding: list[float], *, k: int = 5, filter: dict[str, str] | None = None
    ) -> list[tuple[Document, float]]: ...

    async def delete(self, ids: list[str]) -> bool: ...


def cosine_similarity(a: list[float], b: list[float]) -> float:
    a_arr = np.array(a, dtype=np.float32)
    b_arr = np.array(b, dtype=np.float32)
    norm_a = np.linalg.norm(a_arr)
    norm_b = np.linalg.norm(b_arr)
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return float(np.dot(a_arr, b_arr) / (norm_a * norm_b))


def _matches(doc: Document, filter: dict[str, str] | None) -> bool:
    return not filter or all(doc.metadata.get(k) == v for k, v in filter.items())


class MemoryVectorStore:
    """Non-persistent store ranked by cosine similarity."""

    def __init__(self) -> None:
        self._documents: dict[str, Document] = {}
        self._embeddings: dict[str, list[float]] = {}

    async def add_documents(
        self,
        documents: list[Document],
        embeddings: list[list[float]],
        *,
        ids: list[str] | None = None,
    ) -> list[str]:
        if len(documents) != len(embeddings):
            raise ValueError(
                f"Documents ({len(documents)}) and embeddings ({len(embeddings)}) length mismatch"
            )
        if ids is None:
            ids = [str(uuid.uuid4()) for _ in documents]
        elif len(ids) != len(documents):
            raise ValueError(f"IDs ({len(ids)}) and documents ({len(documents)}) length mismatch")
        for doc_id, doc, embedding in zip(ids, documents, embeddings, strict=True):
            self._documents[doc_id] = doc
            self._embeddings[doc_id] = embedding
        return ids

    async def similarity_search(
        self, query_embedding: list[float], *, k: int = 5, filter: dict[str, str] | None = None
    ) -> list[Document]:
        scored = await self.similarity_search_with_score(query_embedding, k=k, filter=filter)
        return [doc for doc, _ in scored]

    async def similarity_search_with_score(
        self, query_embedding: list[float], *, k: int = 5, filter: dict[str, str] | None = None
    ) -> list[tuple[Document, float]]:
        scored = [
            (doc_id, cosine_similarity(query_embedding, emb))
            for doc_id, emb in self._embeddings.items()
            if _matches(self._documents[doc_id], filter)
        ]
        scored.sort(key=lambda x: x[1], reverse=True)
        return [(self._documents[doc_id], score) for doc_id, score in scored[:k]]

    async def delete(self, ids: list[str]) -> bool:
        for doc_id in ids:
            self._documents.pop(doc_id, None)
            self._embeddings.pop(doc_id, None)
        return True

    def __len__(self) -> int:
        return len(self._documents)
