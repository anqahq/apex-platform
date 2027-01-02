"""Knowledge ingestion & processing service."""

import asyncio
import logging
import re
from collections.abc import Awaitable
from typing import TYPE_CHECKING, Any, Callable, Optional
from uuid import UUID, uuid5

from apex.core.exceptions import NotFoundError, ValidationError
from apex.ml.rag.embeddings import EmbeddingServiceLike
from apex.rag import Document as VectorDocument
from apex.rag import split_document
from apex.repositories.embedding_meta_repository import EmbeddingMetaRepository
from apex.repositories.knowledge_repository import (
    DocumentRepository,
    KnowledgeBaseRepository,
)
from apex.repositories.tool_repository import ToolRepository
from apex.services.embedding_errors import embedding_failure_message, is_transient_embedding_error
from apex.services.name_conflicts import knowledge_base_name_taken
from apex.storage.vector_store import ApexVectorStore

if TYPE_CHECKING:
    from apex.models.knowledge import Document
    from apex.models.knowledge import KnowledgeBase
    from apex.models.tool import Tool

logger = logging.getLogger(__name__)

DOCUMENT_STATUS_PROCESSING = "processing"
DOCUMENT_STATUS_READY = "ready"
DOCUMENT_STATUS_FAILED = "failed"


VECTOR_ID_NAMESPACE = UUID("6f1c2b0e-7d34-4a8e-9c55-3b1e8f0a2d47")


def vector_id_for(document_id: UUID, chunk_index: int | None) -> str:
    """Deterministic vector id so a retried embed job overwrites instead of duplicating."""
    return str(uuid5(VECTOR_ID_NAMESPACE, f"{document_id}:{chunk_index}"))


class KnowledgeService:
    """Service for managing knowledge bases and documents."""

    def __init__(
        self,
        knowledge_base_repo: KnowledgeBaseRepository,
        document_repo: DocumentRepository,
        vector_store: ApexVectorStore,
        embedding_service: EmbeddingServiceLike,
        tool_repo: ToolRepository,
        embedding_meta_repo: Optional[EmbeddingMetaRepository] = None,
        embedding_model_id: str = "",
    ):
        """Initialize knowledge service.

        Args:
            knowledge_base_repo: Knowledge base repository
            document_repo: Document repository
            vector_store: Vector store instance
            embedding_service: Embedding service
            tool_repo: Tool repository (knowledge-base tools)
        """
        self.kb_repo = knowledge_base_repo
        self.doc_repo = document_repo
        self.vector_store = vector_store
        self.embedding_service = embedding_service
        self.tool_repo = tool_repo
        self.embedding_meta_repo = embedding_meta_repo
        self.embedding_model_id = embedding_model_id

    def _generate_slug(self, name: str) -> str:
        """Generate URL-friendly slug from name.

        Args:
            name: Knowledge base name

        Returns:
            URL-friendly slug
        """
        slug = name.lower().strip()
        slug = re.sub(r"[^\w\s-]", "", slug)
        slug = re.sub(r"[-\s]+", "-", slug)
        return slug

    async def create_knowledge_base(
        self,
        name: str,
        organization_id: UUID,
        description: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> "KnowledgeBase":
        """Create a new knowledge base.

        Args:
            name: Knowledge base name
            organization_id: Organization ID
            description: Optional description
            metadata: Optional metadata

        Returns:
            Created knowledge base
        """
        slug = self._generate_slug(name)

        # Check if slug already exists
        existing = await self.kb_repo.get_by_slug(slug, organization_id)
        if existing:
            # Append number to make unique
            counter = 1
            while existing:
                new_slug = f"{slug}-{counter}"
                existing = await self.kb_repo.get_by_slug(new_slug, organization_id)
                if not existing:
                    slug = new_slug
                    break
                counter += 1

        async with knowledge_base_name_taken(name):
            kb = await self.kb_repo.create(
                name=name,
                slug=slug,
                description=description,
                organization_id=organization_id,
                meta_data=metadata or {},
            )

        logger.info(f"Created knowledge base: {name} (id: {kb.id})")
        return kb

    async def update_knowledge_base(
        self,
        knowledge_base_id: UUID,
        name: Optional[str] = None,
        description: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> "KnowledgeBase":
        """Update a knowledge base.

        Args:
            knowledge_base_id: Knowledge base ID
            name: Optional new name
            description: Optional new description
            metadata: Optional new metadata

        Returns:
            Updated knowledge base
        """
        kb = await self.kb_repo.get(knowledge_base_id)
        if not kb:
            raise NotFoundError(f"Knowledge base {knowledge_base_id} not found")

        update_data: dict[str, Any] = {}
        if name is not None:
            update_data["name"] = name
            # Regenerate slug if name changed
            update_data["slug"] = self._generate_slug(name)
        if description is not None:
            update_data["description"] = description
        if metadata is not None:
            update_data["meta_data"] = metadata

        if update_data:
            async with knowledge_base_name_taken(update_data.get("name")):
                updated_kb = await self.kb_repo.update(knowledge_base_id, **update_data)
            if updated_kb is None:
                raise NotFoundError(f"Knowledge base {knowledge_base_id} not found")
            logger.info(f"Updated knowledge base: {kb.name} (id: {kb.id})")
            return updated_kb

        return kb

    async def delete_knowledge_base(self, knowledge_base_id: UUID) -> None:
        """Delete a knowledge base and all its documents.

        Args:
            knowledge_base_id: Knowledge base ID
        """
        kb = await self.kb_repo.get(knowledge_base_id)
        if not kb:
            raise NotFoundError(f"Knowledge base {knowledge_base_id} not found")

        # Delete all documents from vector store
        documents = await self.doc_repo.get_by_knowledge_base(knowledge_base_id)
        if documents:
            vector_ids = [doc.vector_id for doc in documents if doc.vector_id and doc.vector_id.strip()]
            if vector_ids:
                await self.vector_store.delete_documents(vector_ids, knowledge_base_id)

        # Delete documents from database
        for doc in documents:
            await self.doc_repo.delete(doc.id)

        # Delete knowledge base
        await self.kb_repo.delete(knowledge_base_id)

        logger.info(f"Deleted knowledge base: {kb.name} (id: {kb.id})")

    async def delete_document(
        self, document_id: UUID, knowledge_base_id: Optional[UUID] = None
    ) -> None:
        """Delete a single document, optionally requiring it to belong to a KB."""
        doc = await self.doc_repo.get(document_id)
        if not doc or (
            knowledge_base_id is not None and doc.knowledge_base_id != knowledge_base_id
        ):
            raise NotFoundError("Document not found")

        # Delete from vector store if vector_id exists
        if doc.vector_id:
            await self.vector_store.delete_documents([doc.vector_id], doc.knowledge_base_id)

        # Delete from database
        await self.doc_repo.delete(document_id)

        logger.info(f"Deleted document {document_id} from knowledge base {doc.knowledge_base_id}")

    async def list_knowledge_bases(self, organization_id: UUID) -> list["KnowledgeBase"]:
        return await self.kb_repo.get_by_organization(organization_id)

    async def list_documents(
        self, knowledge_base_id: UUID, skip: int = 0, limit: int = 1000
    ) -> list["Document"]:
        return await self.doc_repo.get_by_knowledge_base(knowledge_base_id, skip, limit)

    async def search(
        self, knowledge_base_id: UUID, query: str, k: int
    ) -> list[tuple[Any, float]]:
        """Embed the query and return the top-k (document, score) pairs."""
        query_embedding = (await self.embedding_service.embed(query))["embeddings"][0]
        return await self.vector_store.search_with_score(
            query_embedding, k=k, knowledge_base_id=knowledge_base_id, query_text=query
        )

    async def delete_documents(
        self, knowledge_base_id: UUID, document_ids: list[UUID]
    ) -> None:
        """Delete documents of one KB: one ownership query, one vector delete, one DB delete."""
        unique_ids = list(dict.fromkeys(document_ids))
        docs = await self.doc_repo.get_by_ids(unique_ids)
        owned = {d.id: d for d in docs if d.knowledge_base_id == knowledge_base_id}
        for doc_id in unique_ids:
            if doc_id not in owned:
                raise NotFoundError(
                    f"Document {doc_id} not found or doesn't belong to this knowledge base"
                )

        vector_ids = [d.vector_id for d in owned.values() if d.vector_id and d.vector_id.strip()]
        if vector_ids:
            await self.vector_store.delete_documents(vector_ids, knowledge_base_id)
        await self.doc_repo.delete_by_ids(unique_ids)

    async def ingest_documents(
        self,
        knowledge_base_id: UUID,
        documents: list[dict],
        chunk_size: int,
        chunk_overlap: int,
        enqueue_embedding: Callable[[UUID, list[UUID]], Awaitable[None]],
    ) -> list["Document"]:
        """Chunk and persist documents; the embedding job commits with the chunk rows."""
        created = await self.upload_documents(
            knowledge_base_id, documents, chunk_size, chunk_overlap
        )
        if created:
            await enqueue_embedding(knowledge_base_id, [d.id for d in created])
            await self.doc_repo.session.commit()
        return created

    async def list_tools(self, knowledge_base_id: UUID) -> list["Tool"]:
        return await self.tool_repo.get_by_knowledge_base(knowledge_base_id)

    async def _get_kb_tool(self, knowledge_base_id: UUID, tool_id: UUID) -> "Tool":
        tool = await self.tool_repo.get(tool_id)
        if not tool or tool.knowledge_base_id != knowledge_base_id:
            raise NotFoundError("Tool not found")
        if tool.tool_type == "api":
            raise ValidationError(
                "API tools are managed via /tools (tools:edit / tools:delete), not the knowledge base"
            )
        return tool

    async def update_tool(
        self,
        knowledge_base_id: UUID,
        tool_id: UUID,
        name: Optional[str] = None,
        description: Optional[str] = None,
        config: Optional[dict] = None,
    ) -> "Tool":
        """Update a KB tool; `config` is merged into the existing config."""
        tool = await self._get_kb_tool(knowledge_base_id, tool_id)
        update_data: dict[str, Any] = {}
        if name is not None:
            update_data["name"] = name
        if description is not None:
            update_data["description"] = description
        if config is not None:
            update_data["config"] = {**(tool.config or {}), **config}
        if not update_data:
            return tool
        updated = await self.tool_repo.update(tool_id, **update_data)
        if updated is None:
            raise NotFoundError("Tool not found")
        return updated

    async def delete_tool(self, knowledge_base_id: UUID, tool_id: UUID) -> None:
        await self._get_kb_tool(knowledge_base_id, tool_id)
        await self.tool_repo.delete(tool_id)

    def _split_into_chunks(
        self,
        documents: list[dict],
        chunk_size: int,
        chunk_overlap: int,
    ) -> list[dict]:
        all_chunks: list[dict] = []
        for doc_data in documents:
            content = doc_data.get("content", "")
            source = doc_data.get("source", "unknown")
            metadata = doc_data.get("metadata", {})
            chunks = split_document(
                content, chunk_size=chunk_size, chunk_overlap=chunk_overlap
            )
            for i, chunk in enumerate(chunks):
                all_chunks.append(
                    {
                        "content": chunk.content,
                        "source": source,
                        "chunk_index": i,
                        "metadata": {**metadata, "source": source, **chunk.metadata},
                    }
                )
        return all_chunks

    async def upload_documents(
        self,
        knowledge_base_id: UUID,
        documents: list[dict],  # List of {content, source, metadata}
        chunk_size: int = 1000,
        chunk_overlap: int = 200,
    ) -> list["Document"]:
        """Persist chunked rows as processing; embedding runs in a background task."""
        kb = await self.kb_repo.get(knowledge_base_id)
        if not kb:
            raise NotFoundError(f"Knowledge base {knowledge_base_id} not found")

        all_chunks = await asyncio.to_thread(self._split_into_chunks, documents, chunk_size, chunk_overlap)
        logger.info(
            f"Split {len(documents)} documents into {len(all_chunks)} chunks for KB {kb.name}"
        )
        if not all_chunks:
            return []

        db_documents = []
        for chunk in all_chunks:
            db_documents.append(
                {
                    "knowledge_base_id": knowledge_base_id,
                    "content": chunk["content"],
                    "source": chunk["source"],
                    "chunk_index": chunk["chunk_index"],
                    "vector_id": None,
                    "meta_data": chunk["metadata"],
                    "status": DOCUMENT_STATUS_PROCESSING,
                    "status_message": None,
                }
            )

        created_docs = await self.doc_repo.create_batch(db_documents)
        logger.info(
            f"Queued {len(created_docs)} document chunks for embedding in KB {kb.name}"
        )
        return created_docs

    async def _mark_failed(self, rows: list[Any], message: str) -> None:
        for row in rows:
            await self.doc_repo.update(
                row.id, status=DOCUMENT_STATUS_FAILED, status_message=message, vector_id=None
            )

    async def finalize_embeddings_for_documents(
        self,
        knowledge_base_id: UUID,
        document_ids: list[UUID],
        *,
        final_attempt: bool = True,
    ) -> None:
        """Embed processing rows and push vectors; marks ready or failed.

        A transient embedding error is re-raised (rows stay ``processing``) so the job
        queue retries it, unless this is the final attempt.
        """
        if not document_ids:
            return

        docs = await self.doc_repo.get_by_ids(document_ids)
        pending = [
            d
            for d in docs
            if d.knowledge_base_id == knowledge_base_id
            and d.status == DOCUMENT_STATUS_PROCESSING
        ]
        if not pending:
            return

        kb = await self.kb_repo.get(knowledge_base_id)
        if not kb:
            logger.warning(
                "finalize_embeddings: knowledge base %s missing", knowledge_base_id
            )
            await self._mark_failed(pending, "Knowledge base not found")
            return

        pending.sort(key=lambda d: d.created_at)
        texts = [d.content for d in pending]

        try:
            embeddings = await self.embedding_service.embed_documents(texts)
            vector_docs: list[VectorDocument] = []
            for row in pending:
                raw_meta = {
                    **(row.meta_data or {}),
                    "knowledge_base_id": str(knowledge_base_id),
                    "chunk_index": str(
                        row.chunk_index if row.chunk_index is not None else ""
                    ),
                }
                metadata_str = {k: str(v) for k, v in raw_meta.items()}
                vector_docs.append(
                    VectorDocument(content=row.content, metadata=metadata_str)
                )

            vector_ids = await self.vector_store.add_documents(
                vector_docs,
                embeddings,
                knowledge_base_id=knowledge_base_id,
                ids=[vector_id_for(row.id, row.chunk_index) for row in pending],
            )

            for row, vector_id in zip(pending, vector_ids):
                await self.doc_repo.update(
                    row.id,
                    vector_id=vector_id,
                    status=DOCUMENT_STATUS_READY,
                    status_message=None,
                )

            if self.embedding_meta_repo and self.embedding_model_id:
                await self.embedding_meta_repo.record_model_if_absent(self.embedding_model_id)

            logger.info(
                "Finalized %s embeddings for KB %s",
                len(pending),
                knowledge_base_id,
            )
        except Exception as e:
            logger.exception(
                "Embedding failed for KB %s (%s chunks)", knowledge_base_id, len(pending)
            )
            if is_transient_embedding_error(e) and not final_attempt:
                raise
            await self._mark_failed(pending, embedding_failure_message(e))
