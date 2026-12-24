"""Chat endpoints."""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import get_current_principal
from apex.api.rate_limit import user_rate_limit
from apex.api.v1.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ConversationStateMetadataResponse,
    ConversationStateResponse,
)
from apex.core.config import settings
from apex.core.database import get_db
from apex.repositories.agent_repository import AgentRepository
from apex.repositories.chat_event_repository import ChatEventRepository
from apex.repositories.tool_repository import AgentToolRepository, ToolRepository
from apex.services.chat_service import ChatService
from apex.services.guardrail_service import GuardrailService
from apex.services.pii_detector import PiiDetector
from apex.services.rag_tool_service import RAGToolService
from apex.repositories.audit_log_repository import AuditLogRepository
from apex.ml.rag.embeddings import EmbeddingService
from apex.storage.vector_store import ApexVectorStore
from apex.storage.conversation_state_store import ConversationStateStore
from apex.repositories.connection_repository import ConnectionRepository
from apex.repositories.org_quota_repository import OrgQuotaRepository
from apex.repositories.webhook_repository import WebhookDeliveryRepository, WebhookRepository
from apex.services.quota_service import QuotaService
from apex.services.webhook_service import WebhookService
from apex.core.exceptions import QuotaExceeded

logger = logging.getLogger(__name__)

router = APIRouter(tags=["chat"])

# Fallback global services (used if app state not available)
_vector_store: ApexVectorStore | None = None
_embedding_service: EmbeddingService | None = None


def get_vector_store(request: Request) -> ApexVectorStore:
    """Get vector store instance from app state or create fallback."""
    # Try to get from app state (preloaded)
    if hasattr(request.app.state, "vector_store") and request.app.state.vector_store:
        return request.app.state.vector_store
    
    # Fallback to global singleton
    global _vector_store
    if _vector_store is None:
        from apex.storage.vector_store import create_vector_store
        _vector_store = create_vector_store()
    return _vector_store


def get_embedding_service(request: Request) -> EmbeddingService:
    """Get embedding service instance from app state or create fallback."""
    # Try to get from app state (preloaded)
    if hasattr(request.app.state, "embedding_service") and request.app.state.embedding_service:
        return request.app.state.embedding_service
    
    # Fallback to lazy loading
    global _embedding_service
    if _embedding_service is None:
        _embedding_service = EmbeddingService(
            model_name=settings.embedding_model,
            batch_size=settings.embedding_batch_size,
        )
    return _embedding_service


def get_conversation_state_store(request: Request) -> ConversationStateStore | None:
    """Get conversation state store from app state."""
    return getattr(request.app.state, "conversation_state_store", None)


def get_chat_service(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ChatService:
    """Get chat service instance."""
    vector_store = get_vector_store(request)
    embedding_service = get_embedding_service(request)
    conversation_state_store = get_conversation_state_store(request)

    rag_tool_service = RAGToolService(
        tool_repository=ToolRepository(db),
        vector_retriever=vector_store,
        embedding_service=embedding_service,
        chat_model=None,
    )

    guardrail_service: GuardrailService | None = None
    registry = getattr(request.app.state, "guardrail_registry", None)
    if registry is not None:
        guardrail_service = GuardrailService(
            registry=registry,
            connection_repo=ConnectionRepository(db),
        )

    redis = getattr(request.app.state, "redis", None)

    webhook_service = WebhookService(
        webhook_repo=WebhookRepository(db),
        delivery_repo=WebhookDeliveryRepository(db),
        redis=redis,
    )

    quota_service: QuotaService | None = None
    if redis is not None:
        quota_service = QuotaService(
            repo=OrgQuotaRepository(db),
            redis=redis,
            webhook_service=webhook_service,
        )

    return ChatService(
        agent_repo=AgentRepository(db),
        tool_repo=ToolRepository(db),
        agent_tool_repo=AgentToolRepository(db),
        rag_tool_service=rag_tool_service,
        conversation_state_store=conversation_state_store,
        chat_event_repo=ChatEventRepository(db),
        guardrail_service=guardrail_service,
        pii_detector=PiiDetector(),
        audit_log_repo=AuditLogRepository(db),
        webhook_service=webhook_service,
        quota_service=quota_service,
    )


@router.post("/{agent_id}/chat", response_model=ChatResponse,
             dependencies=[Depends(user_rate_limit(limit=60, window=60, prefix="chat"))])
async def chat_with_agent(
    agent_id: UUID,
    chat_request: ChatRequest,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
    chat_service: ChatService = Depends(get_chat_service),
):
    """Chat with an agent.

    Args:
        agent_id: Agent ID
        chat_request: Chat request with user message
        db: Database session
        user_data: Current user data from token
        chat_service: Chat service instance

    Returns:
        Chat response with assistant message and metadata

    Raises:
        HTTPException: If agent not found, unauthorized, or execution fails
    """
    organization_id = UUID(user_data.get("org_id"))
    user_id = UUID(user_data.get("sub"))

    try:
        response = await chat_service.chat(
            agent_id=agent_id,
            user_message=chat_request.message,
            organization_id=organization_id,
            principal=str(user_id),
            conversation_id=chat_request.conversation_id,
            attachments=[a.model_dump() for a in chat_request.attachments] if chat_request.attachments else None,
            source="portal",
        )
        return ChatResponse(**response)
    except QuotaExceeded as e:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"message": "Monthly usage quota reached", "quota_reset_at": e.reset_at},
        )
    except ValueError as e:
        logger.error(f"Chat error: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        logger.error(f"Unexpected chat error: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Chat execution failed: {str(e)}",
        )


@router.get(
    "/{agent_id}/conversations/{conversation_id}/state",
    response_model=ConversationStateResponse,
)
async def get_conversation_state(
    agent_id: UUID,
    conversation_id: UUID,
    request: Request,
    user_data: dict = Depends(get_current_principal),
):
    """Return conversation state from Redis for the current user (debug panel)."""
    user_id = UUID(user_data.get("sub"))
    store = get_conversation_state_store(request)
    if not store:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Conversation state store (Redis) unavailable",
        )
    state = await store.get(str(user_id), conversation_id)
    if state is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation state not found or expired",
        )
    return ConversationStateResponse(
        messages=state.messages,
        metadata=ConversationStateMetadataResponse(**state.metadata.__dict__),
    )


@router.delete("/{agent_id}/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def clear_conversation(
    agent_id: UUID,
    conversation_id: UUID,
    request: Request,
    user_data: dict = Depends(get_current_principal),
):
    """Clear conversation state for the current user (messages + metadata). Called when user clears chat."""
    user_id = UUID(user_data.get("sub"))
    store = get_conversation_state_store(request)
    if not store:
        # Redis unavailable; no state to clear
        return
    await store.delete(str(user_id), conversation_id)
