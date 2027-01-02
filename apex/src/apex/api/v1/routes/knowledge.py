"""Knowledge upload/management endpoints."""

from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Query,
    Form,
    Request,
    UploadFile,
    status,
)

from apex.api.dependencies import get_current_principal, require_permission
from apex.core.security import has_permission
from apex.api.v1.evaluation_providers import RunOnChangeDep
from apex.api.providers import KnowledgeServiceDep, OwnedKnowledgeBase
from apex.api.rate_limit import org_rate_limit
from apex.api.v1.mappers import document_row_to_response, kb_to_response, tool_to_response
from apex.api.v1.schemas.knowledge import (
    BulkDeleteRequest,
    DocumentResponse,
    DocumentUploadRequest,
    DocumentUploadResponse,
    KnowledgeBaseCreate,
    KnowledgeBaseResponse,
    KnowledgeBaseUpdate,
    KnowledgeSearchRequest,
    KnowledgeSearchResponse,
    KnowledgeSearchResult,
)
from apex.api.v1.schemas.tools import ToolResponse, ToolUpdate
from apex.core.audit_actions import Action
from apex.core.config import settings
from apex.jobs.enqueue import enqueue_embed_documents
from apex.models.knowledge import KnowledgeBase
from apex.services.audit_logger import AuditLogger, get_audit_logger
from apex.services.knowledge_service import KnowledgeService
from apex.services.run_on_change import RunOnChange
from apex.services.uploads import extract_documents

router = APIRouter(prefix="/knowledge", tags=["knowledge"])

_view = [Depends(require_permission("knowledge:view"))]
_create = [Depends(require_permission("knowledge:create"))]
_edit = [Depends(require_permission("knowledge:edit"))]
_delete = [Depends(require_permission("knowledge:delete"))]


@router.post("/knowledge-bases", response_model=KnowledgeBaseResponse, status_code=status.HTTP_201_CREATED, dependencies=_create)
async def create_knowledge_base(
    kb_data: KnowledgeBaseCreate,
    request: Request,
    knowledge_service: KnowledgeServiceDep,
    user_data: dict = Depends(get_current_principal),
    audit: AuditLogger = Depends(get_audit_logger),
):
    """Create a new knowledge base."""
    kb = await knowledge_service.create_knowledge_base(
        name=kb_data.name,
        organization_id=UUID(user_data["org_id"]),
        description=kb_data.description,
        metadata=kb_data.metadata,
    )

    await audit.log(
        action=Action.KB_CREATED,
        resource_type="knowledge_base",
        resource_id=kb.id,
        payload={"after": {"name": kb.name}},
        principal=user_data,
        request=request,
    )
    return kb_to_response(kb)


async def _ingest(
    kb: KnowledgeBase,
    documents: list[dict],
    chunk_size: int,
    chunk_overlap: int,
    message: str,
    audit_extra: dict,
    knowledge_service: KnowledgeService,
    audit: AuditLogger,
    user_data: dict,
    request: Request,
    run_on_change: RunOnChange,
) -> DocumentUploadResponse:
    """Shared tail of both upload endpoints: ingest, audit, build the response."""
    created = await knowledge_service.ingest_documents(
        kb.id,
        documents,
        chunk_size,
        chunk_overlap,
        lambda kb_id, ids: enqueue_embed_documents(
            knowledge_service.doc_repo.session, kb_id, ids, kb.organization_id
        ),
    )
    if not created:
        return DocumentUploadResponse(documents=[], message="No document content to import")

    await audit.log(
        action=Action.DOCUMENT_UPLOADED,
        resource_type="document",
        resource_id=kb.id,
        payload={"count": len(created), **audit_extra, "knowledge_base_id": str(kb.id)},
        principal=user_data,
        request=request,
    )
    await run_on_change.knowledge_changed(kb.id, kb.organization_id)
    return DocumentUploadResponse(
        documents=[document_row_to_response(d) for d in created],
        message=message.format(count=len(created)),
    )


@router.get("/knowledge-bases", response_model=list[KnowledgeBaseResponse], dependencies=_view)
async def list_knowledge_bases(
    knowledge_service: KnowledgeServiceDep,
    user_data: dict = Depends(get_current_principal),
):
    """List all knowledge bases for the organization."""
    kbs = await knowledge_service.list_knowledge_bases(UUID(user_data["org_id"]))
    return [kb_to_response(kb) for kb in kbs]


@router.get("/knowledge-bases/{kb_id}", response_model=KnowledgeBaseResponse, dependencies=_view)
async def get_knowledge_base(kb: OwnedKnowledgeBase):
    """Get a knowledge base by ID."""
    return kb_to_response(kb)


@router.put("/knowledge-bases/{kb_id}", response_model=KnowledgeBaseResponse, dependencies=_edit)
async def update_knowledge_base(
    kb: OwnedKnowledgeBase,
    kb_data: KnowledgeBaseUpdate,
    request: Request,
    knowledge_service: KnowledgeServiceDep,
    user_data: dict = Depends(get_current_principal),
    audit: AuditLogger = Depends(get_audit_logger),
):
    """Update a knowledge base."""
    updated_kb = await knowledge_service.update_knowledge_base(
        knowledge_base_id=kb.id,
        name=kb_data.name,
        description=kb_data.description,
        metadata=kb_data.metadata,
    )

    await audit.log(
        action=Action.KB_UPDATED,
        resource_type="knowledge_base",
        resource_id=kb.id,
        payload={"after": {"name": updated_kb.name}},
        principal=user_data,
        request=request,
    )
    return kb_to_response(updated_kb)


@router.delete("/knowledge-bases/{kb_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=_delete)
async def delete_knowledge_base(
    kb: OwnedKnowledgeBase,
    request: Request,
    knowledge_service: KnowledgeServiceDep,
    user_data: dict = Depends(get_current_principal),
    audit: AuditLogger = Depends(get_audit_logger),
):
    """Delete a knowledge base and all its documents."""
    await knowledge_service.delete_knowledge_base(knowledge_base_id=kb.id)
    await audit.log(
        action=Action.KB_DELETED,
        resource_type="knowledge_base",
        resource_id=kb.id,
        principal=user_data,
        request=request,
    )


@router.get("/knowledge-bases/{kb_id}/documents", response_model=list[DocumentResponse], dependencies=_view)
async def list_documents(
    kb: OwnedKnowledgeBase,
    knowledge_service: KnowledgeServiceDep,
    skip: int = Query(0, ge=0),
    limit: int = Query(1000, ge=1, le=1000),
):
    """List the documents (chunks) of a knowledge base, oldest first; page with skip and limit."""
    documents = await knowledge_service.list_documents(kb.id, skip, limit)
    return [document_row_to_response(doc) for doc in documents]


@router.post("/knowledge-bases/{kb_id}/search", response_model=KnowledgeSearchResponse, dependencies=_view)
async def search_documents(
    kb: OwnedKnowledgeBase,
    search_request: KnowledgeSearchRequest,
    knowledge_service: KnowledgeServiceDep,
):
    """Search a knowledge base by semantic similarity; returns top-k chunks with scores."""
    results = await knowledge_service.search(kb.id, search_request.query, search_request.k)
    return KnowledgeSearchResponse(
        results=[
            KnowledgeSearchResult(content=doc.content, score=score, metadata=doc.metadata or {})
            for doc, score in results
        ]
    )


@router.delete(
    "/knowledge-bases/{kb_id}/documents/{doc_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=_delete,
)
async def delete_document(
    kb: OwnedKnowledgeBase,
    doc_id: UUID,
    request: Request,
    knowledge_service: KnowledgeServiceDep,
    run_on_change: RunOnChangeDep,
    user_data: dict = Depends(get_current_principal),
    audit: AuditLogger = Depends(get_audit_logger),
):
    """Delete a document from a knowledge base."""
    await knowledge_service.delete_document(doc_id, knowledge_base_id=kb.id)
    await audit.log(
        action=Action.DOCUMENT_DELETED,
        resource_type="document",
        resource_id=doc_id,
        payload={"knowledge_base_id": str(kb.id)},
        principal=user_data,
        request=request,
    )
    await run_on_change.knowledge_changed(kb.id, kb.organization_id)


@router.post(
    "/knowledge-bases/{kb_id}/documents/bulk-delete",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=_delete,
)
async def bulk_delete_documents(
    kb: OwnedKnowledgeBase,
    delete_request: BulkDeleteRequest,
    request: Request,
    knowledge_service: KnowledgeServiceDep,
    run_on_change: RunOnChangeDep,
    user_data: dict = Depends(get_current_principal),
    audit: AuditLogger = Depends(get_audit_logger),
):
    """Bulk delete documents from a knowledge base."""
    await knowledge_service.delete_documents(kb.id, delete_request.document_ids)
    await audit.log(
        action=Action.DOCUMENT_BULK_DELETED,
        resource_type="document",
        resource_id=kb.id,
        payload={
            "knowledge_base_id": str(kb.id),
            "document_ids": [str(i) for i in delete_request.document_ids],
        },
        principal=user_data,
        request=request,
    )
    await run_on_change.knowledge_changed(kb.id, kb.organization_id)


@router.post(
    "/knowledge-bases/{kb_id}/documents",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=_edit,
)
async def upload_documents(
    kb: OwnedKnowledgeBase,
    request: Request,
    upload_request: DocumentUploadRequest,
    knowledge_service: KnowledgeServiceDep,
    run_on_change: RunOnChangeDep,
    user_data: dict = Depends(get_current_principal),
    audit: AuditLogger = Depends(get_audit_logger),
):
    """Upload text documents to a knowledge base."""
    documents = [
        {"content": doc.content, "source": doc.source, "metadata": doc.metadata}
        for doc in upload_request.documents
    ]
    return await _ingest(
        kb,
        documents,
        upload_request.chunk_size,
        upload_request.chunk_overlap,
        "Queued {count} chunk(s) for embedding",
        {},
        knowledge_service,
        audit,
        user_data,
        request,
        run_on_change,
    )


@router.post(
    "/knowledge-bases/{kb_id}/documents/upload-files",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(require_permission("knowledge:edit")),
        Depends(org_rate_limit(limit=20, window=60, prefix="doc_upload")),
    ],
)
async def upload_files(
    kb: OwnedKnowledgeBase,
    request: Request,
    knowledge_service: KnowledgeServiceDep,
    run_on_change: RunOnChangeDep,
    files: list[UploadFile] = File(...),
    chunk_size: int = Form(1000),
    chunk_overlap: int = Form(200),
    user_data: dict = Depends(get_current_principal),
    audit: AuditLogger = Depends(get_audit_logger),
):
    """Upload files (.txt, .md, .pdf, .docx) to a knowledge base."""
    documents = await extract_documents(
        list(files), settings.max_upload_size_mb * 1024 * 1024
    )
    return await _ingest(
        kb,
        documents,
        chunk_size,
        chunk_overlap,
        "Queued {count} chunk(s) from " + f"{len(files)} file(s) for embedding",
        {"files": len(files)},
        knowledge_service,
        audit,
        user_data,
        request,
        run_on_change,
    )


@router.get("/knowledge-bases/{kb_id}/tools", response_model=list[ToolResponse], dependencies=_view)
async def list_tools(
    kb: OwnedKnowledgeBase,
    knowledge_service: KnowledgeServiceDep,
    user_data: dict = Depends(get_current_principal),
):
    """List all tools for a knowledge base; config (may hold API headers) only with tools:view."""
    tools = await knowledge_service.list_tools(kb.id)
    with_config = has_permission(user_data.get("permissions", []), "tools:view")
    return [tool_to_response(tool, with_config) for tool in tools]


@router.put("/knowledge-bases/{kb_id}/tools/{tool_id}", response_model=ToolResponse, dependencies=_edit)
async def update_tool(
    kb: OwnedKnowledgeBase,
    tool_id: UUID,
    tool_data: ToolUpdate,
    request: Request,
    knowledge_service: KnowledgeServiceDep,
    user_data: dict = Depends(get_current_principal),
    audit: AuditLogger = Depends(get_audit_logger),
):
    """Update a tool for a knowledge base (config is merged)."""
    tool = await knowledge_service.update_tool(
        kb.id,
        tool_id,
        name=tool_data.name,
        description=tool_data.description,
        config=tool_data.config,
    )
    await audit.log(
        action=Action.TOOL_UPDATED,
        resource_type="tool",
        resource_id=tool_id,
        payload={"knowledge_base_id": str(kb.id), "after": {"name": tool.name}},
        principal=user_data,
        request=request,
    )
    return tool_to_response(tool, has_permission(user_data.get("permissions", []), "tools:view"))


@router.delete(
    "/knowledge-bases/{kb_id}/tools/{tool_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=_delete,
)
async def delete_tool(
    kb: OwnedKnowledgeBase,
    tool_id: UUID,
    request: Request,
    knowledge_service: KnowledgeServiceDep,
    user_data: dict = Depends(get_current_principal),
    audit: AuditLogger = Depends(get_audit_logger),
):
    """Delete a tool from a knowledge base."""
    await knowledge_service.delete_tool(kb.id, tool_id)
    await audit.log(
        action=Action.TOOL_DELETED,
        resource_type="tool",
        resource_id=tool_id,
        payload={"knowledge_base_id": str(kb.id)},
        principal=user_data,
        request=request,
    )
