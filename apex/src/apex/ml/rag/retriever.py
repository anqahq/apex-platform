"""Custom retriever with schema awareness."""

import logging
from typing import Optional
from uuid import UUID

from apex.rag import RetrievalResult, VectorRetriever
from apex.storage.vector_store import ApexVectorStore

logger = logging.getLogger(__name__)


class KnowledgeBaseRetriever(VectorRetriever):
    """Retriever for a specific knowledge base."""

    def __init__(
        self,
        vector_store: ApexVectorStore,
        embedding_model,
        knowledge_base_id: Optional[UUID] = None,
    ):
        """Initialize knowledge base retriever.

        Args:
            vector_store: ApexVectorStore instance
            embedding_model: Embedding model for queries
            knowledge_base_id: Optional knowledge base ID for filtering
        """
        # Create a wrapper that filters by knowledge_base_id
        self.knowledge_base_id = knowledge_base_id
        self.apex_store = vector_store

        # Initialize parent with the underlying store
        super().__init__(store=vector_store.store, embedding_model=embedding_model)

    async def retrieve(
        self,
        query: str,
        *,
        k: int = 5,
        metadata_filters: dict | None = None,
    ) -> list[RetrievalResult]:
        """Retrieve documents for a query."""
        query_embedding = await self.embedding_model.embed_query(query)
        raw_results = await self.apex_store.search_with_score(
            query_embedding,
            k=k,
            knowledge_base_id=self.knowledge_base_id,
            metadata_filters=metadata_filters,
            query_text=query,
        )
        return [
            RetrievalResult(document=doc, score=score)
            for doc, score in raw_results
        ]


class MultiKnowledgeBaseRetriever(VectorRetriever):
    """Retriever that searches several knowledge bases and merges top results."""

    def __init__(
        self,
        vector_store: ApexVectorStore,
        embedding_model,
        knowledge_base_ids: list[UUID],
    ):
        if not isinstance(vector_store, ApexVectorStore):
            raise TypeError("MultiKnowledgeBaseRetriever requires ApexVectorStore")
        self.knowledge_base_ids = list(dict.fromkeys(knowledge_base_ids))
        self.apex_store = vector_store
        super().__init__(store=vector_store.store, embedding_model=embedding_model)

    async def retrieve(
        self,
        query: str,
        *,
        k: int = 5,
        metadata_filters: dict | None = None,
    ) -> list[RetrievalResult]:
        query_embedding = await self.embedding_model.embed_query(query)
        raw_results = await self.apex_store.search_with_score_for_knowledge_bases(
            query_embedding,
            k=k,
            knowledge_base_ids=self.knowledge_base_ids,
            metadata_filters=metadata_filters,
            query_text=query,
        )
        return [
            RetrievalResult(document=doc, score=score)
            for doc, score in raw_results
        ]
