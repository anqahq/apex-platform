"""ORM model -> response schema mappers."""

from datetime import datetime

from apex.api.v1.schemas.knowledge import DocumentResponse, KnowledgeBaseResponse
from apex.api.v1.schemas.tools import ToolResponse
from apex.models.knowledge import Document as DocumentRow
from apex.models.knowledge import KnowledgeBase
from apex.models.tool import Tool


def _iso(value: datetime) -> str:
    return value.isoformat()


def kb_to_response(kb: KnowledgeBase) -> KnowledgeBaseResponse:
    return KnowledgeBaseResponse(
        id=kb.id,
        name=kb.name,
        slug=kb.slug,
        description=kb.description,
        organization_id=kb.organization_id,
        metadata=kb.meta_data,
        created_at=_iso(kb.created_at),
        updated_at=_iso(kb.updated_at),
    )


def document_row_to_response(doc: DocumentRow) -> DocumentResponse:
    return DocumentResponse(
        id=doc.id,
        knowledge_base_id=doc.knowledge_base_id,
        content=doc.content,
        source=doc.source,
        chunk_index=doc.chunk_index,
        vector_id=doc.vector_id,
        metadata=doc.meta_data,
        status=doc.status,
        status_message=doc.status_message,
        created_at=_iso(doc.created_at),
        updated_at=_iso(doc.updated_at),
    )


def tool_to_response(tool: Tool) -> ToolResponse:
    return ToolResponse(
        id=tool.id,
        name=tool.name,
        description=tool.description,
        tool_type=tool.tool_type,
        knowledge_base_id=tool.knowledge_base_id,
        config=tool.config,
        organization_id=tool.organization_id,
        created_at=_iso(tool.created_at),
        updated_at=_iso(tool.updated_at),
    )
