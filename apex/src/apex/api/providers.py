"""Shared FastAPI dependencies for the knowledge stack (vector store, embeddings, service)."""

from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import get_current_principal
from apex.core.config import settings
from apex.core.database import get_db
from apex.core.exceptions import NotFoundError
from apex.ml.rag.embeddings import EmbeddingService
from apex.models.knowledge import KnowledgeBase
from apex.repositories.knowledge_repository import (
    DocumentRepository,
    KnowledgeBaseRepository,
)
from apex.repositories.tool_repository import ToolRepository
from apex.services.knowledge_service import KnowledgeService
from apex.storage.vector_store import ApexVectorStore, create_vector_store

# Fallback process-wide instances, used when app.state has none preloaded.
_vector_store: ApexVectorStore | None = None
_embedding_service: EmbeddingService | None = None


def get_vector_store(request: Request) -> ApexVectorStore:
    """Vector store from app state, else a lazily created process-wide fallback."""
    preloaded = getattr(request.app.state, "vector_store", None)
    if preloaded:
        return preloaded

    global _vector_store
    if _vector_store is None:
        _vector_store = create_vector_store()
    return _vector_store


def get_embedding_service(request: Request) -> EmbeddingService:
    """Embedding service from app state, else a lazily created process-wide fallback."""
    preloaded = getattr(request.app.state, "embedding_service", None)
    if preloaded:
        return preloaded

    global _embedding_service
    if _embedding_service is None:
        _embedding_service = EmbeddingService(
            model_name=settings.embedding_model,
            batch_size=settings.embedding_batch_size,
        )
    return _embedding_service


def get_knowledge_base_repository(
    db: AsyncSession = Depends(get_db),
) -> KnowledgeBaseRepository:
    return KnowledgeBaseRepository(db)


def get_knowledge_service(
    db: AsyncSession = Depends(get_db),
    vector_store: ApexVectorStore = Depends(get_vector_store),
    embedding_service: EmbeddingService = Depends(get_embedding_service),
) -> KnowledgeService:
    return KnowledgeService(
        knowledge_base_repo=KnowledgeBaseRepository(db),
        document_repo=DocumentRepository(db),
        tool_repo=ToolRepository(db),
        vector_store=vector_store,
        embedding_service=embedding_service,
    )


async def get_owned_knowledge_base(
    kb_id: UUID,
    kb_repo: KnowledgeBaseRepository = Depends(get_knowledge_base_repository),
    principal: dict = Depends(get_current_principal),
) -> KnowledgeBase:
    """Return the KB in the path, or 404 unless it belongs to the principal's org."""
    kb = await kb_repo.get(kb_id)
    if kb is None or kb.organization_id != UUID(str(principal["org_id"])):
        raise NotFoundError("Knowledge base not found")
    return kb


KnowledgeServiceDep = Annotated[KnowledgeService, Depends(get_knowledge_service)]
OwnedKnowledgeBase = Annotated[KnowledgeBase, Depends(get_owned_knowledge_base)]
