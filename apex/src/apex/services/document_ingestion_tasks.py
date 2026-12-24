"""Background tasks for document embedding after upload."""

import logging
from uuid import UUID

from apex.core.config import settings
from apex.core.database import AsyncSessionLocal
from apex.ml.rag.embeddings import EmbeddingService
from apex.repositories.knowledge_repository import (
    DocumentRepository,
    KnowledgeBaseRepository,
)
from apex.repositories.tool_repository import ToolRepository
from apex.services.knowledge_service import KnowledgeService
from apex.storage.vector_store import create_vector_store

logger = logging.getLogger(__name__)


async def finalize_document_embeddings_task(
    knowledge_base_id: UUID,
    document_ids: list[UUID],
) -> None:
    if not document_ids:
        return
    async with AsyncSessionLocal() as session:
        try:
            kb_repo = KnowledgeBaseRepository(session)
            doc_repo = DocumentRepository(session)
            vector_store = create_vector_store()
            embedding_service = EmbeddingService(
                model_name=settings.embedding_model,
                batch_size=settings.embedding_batch_size,
            )
            knowledge_service = KnowledgeService(
                knowledge_base_repo=kb_repo,
                document_repo=doc_repo,
                tool_repo=ToolRepository(session),
                vector_store=vector_store,
                embedding_service=embedding_service,
            )
            await knowledge_service.finalize_embeddings_for_documents(
                knowledge_base_id=knowledge_base_id,
                document_ids=document_ids,
            )
            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception(
                "finalize_document_embeddings_task failed kb=%s doc_count=%s",
                knowledge_base_id,
                len(document_ids),
            )
