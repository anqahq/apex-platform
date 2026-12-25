"""Vector store interface & implementations.

The backing store (pgvector vs memory) is chosen by config so we can
migrate to another backend (e.g. Qdrant) by adding a new implementation
and switching VECTOR_STORE_TYPE.
"""

import logging
from functools import lru_cache
from typing import Any, Optional
from uuid import UUID

from apex.core.config import settings
from apex.rag import Document, MemoryVectorStore, VectorStore
from apex.rag.rerank import Reranker, TEIReranker, rerank_results

logger = logging.getLogger(__name__)


@lru_cache(maxsize=None)
def _warn_hybrid_unsupported(store_name: str) -> None:
    logger.warning(
        "search_mode=hybrid requested but %s has no full-text search; using vector search",
        store_name,
    )


RESERVED_FILTER_KEYS = frozenset({"knowledge_base_id", "organization_id", "document_id"})


def _llm_filters(metadata_filters: Optional[dict]) -> dict:
    """Metadata filters without any key the store uses for scoping."""
    return {k: v for k, v in (metadata_filters or {}).items() if k not in RESERVED_FILTER_KEYS}


def _scoped_filter(knowledge_base_id: Optional[UUID], metadata_filters: Optional[dict]) -> dict:
    """Filter with the knowledge-base scope applied last; an empty scope is rejected."""
    if not knowledge_base_id:
        raise ValueError("knowledge_base_id is required: refusing an unscoped search")
    return {**_llm_filters(metadata_filters), "knowledge_base_id": str(knowledge_base_id)}


def create_vector_store() -> "ApexVectorStore":
    """Create the vector store based on config (pgvector or memory).

    Use this in app lifespan and route fallbacks so one place controls
    which backend is used. To migrate to Qdrant/etc., add a new type
    and implement apex.rag.VectorStore.
    """
    store_type = (settings.vector_store_type or "pgvector").strip().lower()
    if store_type == "memory":
        backend: VectorStore = MemoryVectorStore()
        logger.info("Using in-memory vector store (not persistent)")
    else:
        # Default: pgvector (persistent)
        from apex.storage.pgvector_store import PgVectorStore

        backend = PgVectorStore(
            settings.database_url,
            table_name=settings.vector_embeddings_table,
            embedding_dimension=settings.embedding_dimension,
        )
        logger.info("Using pgvector vector store (persistent)")
    reranker = (
        TEIReranker(base_url=settings.reranker_base_url, model=settings.reranker_model)
        if settings.reranker_enabled
        else None
    )
    return ApexVectorStore(backend, reranker=reranker, rerank_top_n=settings.rerank_top_n)


class ApexVectorStore:
    """Wrapper around vector store with knowledge base filtering."""

    def __init__(
        self,
        vector_store: VectorStore,
        search_mode: Optional[str] = None,
        reranker: Optional[Reranker] = None,
        rerank_top_n: int = 20,
    ):
        """Initialize vector store wrapper.

        Args:
            vector_store: Underlying vector store implementation
        """
        self.store = vector_store
        self.reranker = reranker
        self.rerank_top_n = rerank_top_n
        self.search_mode = (search_mode or settings.search_mode or "vector").strip().lower()
        logger.info("Initialized Apex vector store")

    async def add_documents(
        self,
        documents: list[Document],
        embeddings: list[list[float]],
        knowledge_base_id: Optional[UUID] = None,
        *,
        ids: Optional[list[str]] = None,
    ) -> list[str]:
        """Add documents to vector store.

        Args:
            documents: List of documents to add
            embeddings: List of embedding vectors
            knowledge_base_id: Optional knowledge base ID for filtering

        Returns:
            List of document IDs
        """
        # Add knowledge_base_id to document metadata if provided
        if knowledge_base_id:
            for doc in documents:
                if doc.metadata is None:
                    doc.metadata = {}
                doc.metadata["knowledge_base_id"] = str(knowledge_base_id)

        return await self.store.add_documents(documents, embeddings, ids=ids)

    async def search(
        self,
        query_embedding: list[float],
        k: int = 5,
        knowledge_base_id: Optional[UUID] = None,
    ) -> list[Document]:
        """Search for similar documents.

        Args:
            query_embedding: Query embedding vector
            k: Number of results to return
            knowledge_base_id: Optional knowledge base ID for filtering

        Returns:
            List of similar documents
        """
        filter_dict = _scoped_filter(knowledge_base_id, None)

        return await self.store.similarity_search(
            query_embedding, k=k, filter=filter_dict
        )

    async def _search_with_score(
        self,
        query_embedding: list[float],
        k: int = 5,
        knowledge_base_id: Optional[UUID] = None,
        metadata_filters: Optional[dict] = None,
        query_text: Optional[str] = None,
    ) -> list[tuple[Document, float]]:
        """Search for similar documents with scores.

        Args:
            query_embedding: Query embedding vector
            k: Number of results to return
            knowledge_base_id: Optional knowledge base ID for filtering
            metadata_filters: Optional additional metadata key/value filters
            query_text: Raw query; enables full-text matching when search_mode is hybrid

        Returns:
            List of (document, score) tuples
        """
        filter_dict = _scoped_filter(knowledge_base_id, metadata_filters)

        if query_text and self._use_hybrid():
            return await self.store.hybrid_search_with_score(  # type: ignore[attr-defined]
                query_embedding, query_text, k=k, filters=[filter_dict]
            )
        return await self.store.similarity_search_with_score(
            query_embedding, k=k, filter=filter_dict
        )

    def _candidates(self, k: int, query_text: Optional[str]) -> int:
        return max(k, self.rerank_top_n) if self.reranker and query_text else k

    async def search_with_score(
        self, query_embedding: list[float], k: int = 5, *args: Any, **kwargs: Any
    ) -> list[tuple[Document, float]]:
        """Scoped search; reranks the top fused results when a reranker is configured."""
        query_text = kwargs.get("query_text")
        results = await self._search_with_score(
            query_embedding, self._candidates(k, query_text), *args, **kwargs
        )
        return await rerank_results(
            self.reranker, query_text, results, k=k, top_n=self.rerank_top_n
        )

    async def search_with_score_for_knowledge_bases(
        self, query_embedding: list[float], *, k: int, **kwargs: Any
    ) -> list[tuple[Document, float]]:
        query_text = kwargs.get("query_text")
        results = await self._search_with_score_for_knowledge_bases(
            query_embedding, k=self._candidates(k, query_text), **kwargs
        )
        return await rerank_results(
            self.reranker, query_text, results, k=k, top_n=self.rerank_top_n
        )

    def _use_hybrid(self) -> bool:
        if self.search_mode != "hybrid":
            return False
        if hasattr(self.store, "hybrid_search_with_score"):
            return True
        _warn_hybrid_unsupported(type(self.store).__name__)
        return False

    async def _search_with_score_for_knowledge_bases(
        self,
        query_embedding: list[float],
        *,
        k: int,
        knowledge_base_ids: list[UUID],
        metadata_filters: Optional[dict] = None,
        query_text: Optional[str] = None,
    ) -> list[tuple[Document, float]]:
        """Top-k similarity search across multiple knowledge bases (merged, global ranking).

        Fetches candidates per base, merges by score, returns the top ``k`` overall.
        """
        if not knowledge_base_ids:
            raise ValueError("knowledge_base_ids is required: refusing an unscoped search")
        unique_ids = list(dict.fromkeys(knowledge_base_ids))
        if len(unique_ids) == 1:
            return await self._search_with_score(
                query_embedding,
                k=k,
                knowledge_base_id=unique_ids[0],
                metadata_filters=metadata_filters,
                query_text=query_text,
            )
        if query_text and self._use_hybrid():
            return await self.store.hybrid_search_with_score(  # type: ignore[attr-defined]
                query_embedding,
                query_text,
                k=k,
                filters=[
                    _scoped_filter(kb_id, metadata_filters)
                    for kb_id in unique_ids
                ],
            )
        per_base = max(k // len(unique_ids) + 3, 5)
        merged: list[tuple[Document, float]] = []
        for kb_id in unique_ids:
            chunk = await self._search_with_score(
                query_embedding,
                k=per_base,
                knowledge_base_id=kb_id,
                metadata_filters=metadata_filters,
            )
            merged.extend(chunk)
        merged.sort(key=lambda x: x[1], reverse=True)
        return merged[:k]

    async def delete_documents(
        self,
        vector_ids: list[str],
        knowledge_base_id: Optional[UUID] = None,
    ) -> bool:
        """Delete documents from vector store by IDs.

        Args:
            vector_ids: List of vector IDs to delete
            knowledge_base_id: Optional knowledge base ID (for validation/filtering)

        Returns:
            True if successful
        """
        # Note: The underlying store doesn't support filtering by knowledge_base_id
        # during delete, so we rely on the caller to provide correct IDs
        return await self.store.delete(vector_ids)
