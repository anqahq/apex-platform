"""Chat endpoints."""

import logging
from uuid import UUID

from apex.api.middleware import get_request_id
from apex.core.error_safety import redact_secrets
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import get_current_principal
from apex.api.providers import get_embedding_service, get_vector_store
from apex.api.rate_limit import user_rate_limit
from apex.api.v1.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ConversationStateMetadataResponse,
    ConversationStateResponse,
)
from apex.core.database import get_db
from apex.runtime import AgentRuntime
from apex.runtime.factory import get_agent_runtime
from apex.services.chat_service import ChatService
from apex.services.chat_wiring import build_chat_service
from apex.services.guardrail_service import GuardrailService
from apex.storage.conversation_state_store import ConversationStateStore
from apex.repositories.connection_repository import ConnectionRepository
from apex.core.exceptions import QuotaExceeded

logger = logging.getLogger(__name__)

router = APIRouter(tags=["chat"])

def get_conversation_state_store(request: Request) -> ConversationStateStore | None:
    """Get conversation state store from app state."""
    return getattr(request.app.state, "conversation_state_store", None)


def get_chat_service(
    request: Request,
    db: AsyncSession = Depends(get_db),
    runtime: AgentRuntime = Depends(get_agent_runtime),
) -> ChatService:
    """Get chat service instance."""
    vector_store = get_vector_store(request)
    embedding_service = get_embedding_service(request)
    conversation_state_store = get_conversation_state_store(request)

    guardrail_service: GuardrailService | None = None
    registry = getattr(request.app.state, "guardrail_registry", None)
    if registry is not None:
        guardrail_service = GuardrailService(
            registry=registry,
            connection_repo=ConnectionRepository(db),
        )

    return build_chat_service(
        db,
        vector_store=vector_store,
        embedding_service=embedding_service,
        runtime=runtime,
        conversation_state_store=conversation_state_store,
        guardrail_service=guardrail_service,
        redis=getattr(request.app.state, "redis", None),
    )


@router.post("/{agent_id}/chat", response_model=ChatResponse,
             dependencies=[Depends(user_rate_limit(limit=60, window=60, prefix="chat"))])
async def chat_with_agent(
    agent_id: UUID,
    chat_request: ChatRequest,
    request: Request,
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
        rid = get_request_id(request)
        logger.error(
            "Unexpected chat error: %s", redact_secrets(str(e)), exc_info=True,
            extra={"request_id": rid},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Chat execution failed. Request ID: {rid}",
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
