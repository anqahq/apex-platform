"""Re-embed knowledge base chunks from the ``documents`` table (source of truth)."""

import logging
from collections.abc import AsyncIterator
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from apex.ml.rag.embeddings import EmbeddingServiceLike
from apex.repositories.knowledge_repository import DocumentRepository, KnowledgeBaseRepository
from apex.repositories.tool_repository import ToolRepository
from apex.services.knowledge_service import DOCUMENT_STATUS_PROCESSING, KnowledgeService
from apex.storage.vector_store import ApexVectorStore

logger = logging.getLogger(__name__)

PAGE_SIZE = 500


async def iter_knowledge_base_ids(kb_repo: KnowledgeBaseRepository) -> AsyncIterator[UUID]:
    skip = 0
    while page := await kb_repo.get_all(skip=skip, limit=PAGE_SIZE):
        for kb in page:
            yield kb.id
        skip += len(page)


async def reembed_knowledge_base(
    session: AsyncSession,
    knowledge_base_id: UUID,
    vector_store: ApexVectorStore,
    embedding_service: EmbeddingServiceLike,
) -> dict[str, int]:
    """Replace all vectors of one KB.

    Old vectors are deleted and the rows set to ``processing`` (and committed) before
    embedding, so a failure leaves the KB visibly not ready (rows end up ``failed``).
    Returns ``{"chunks": n, "ready": n}``.
    """
    kb_repo = KnowledgeBaseRepository(session)
    doc_repo = DocumentRepository(session)
    service = KnowledgeService(
        knowledge_base_repo=kb_repo,
        document_repo=doc_repo,
        tool_repo=ToolRepository(session),
        vector_store=vector_store,
        embedding_service=embedding_service,
    )

    docs = []
    skip = 0
    while page := await doc_repo.get_by_knowledge_base(knowledge_base_id, skip=skip, limit=PAGE_SIZE):
        docs.extend(page)
        skip += len(page)
    if not docs:
        return {"chunks": 0, "ready": 0}

    vector_ids = [d.vector_id for d in docs if d.vector_id]
    if vector_ids:
        await vector_store.delete_documents(vector_ids, knowledge_base_id)
    for doc in docs:
        await doc_repo.update(
            doc.id, vector_id=None, status=DOCUMENT_STATUS_PROCESSING, status_message=None
        )
    await session.commit()

    ids = [d.id for d in docs]
    await service.finalize_embeddings_for_documents(knowledge_base_id, ids)
    await session.commit()

    refreshed = await doc_repo.get_by_ids(ids)
    ready = sum(1 for d in refreshed if d.status == "ready")
    logger.info("Re-embedded KB %s: %s/%s chunks ready", knowledge_base_id, ready, len(docs))
    return {"chunks": len(docs), "ready": ready}
