"""Public chat endpoint — the runtime entry point for external callers."""

import logging
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import AgentSession, get_agent_session
from apex.api.v1.routes.chat import get_chat_service
from apex.api.v1.schemas.public import PublicChatRequest, PublicChatResponse
from apex.core.database import get_db
from apex.services.chat_service import ChatService

logger = logging.getLogger(__name__)

router = APIRouter(tags=["public"])


@router.post("/chat", response_model=PublicChatResponse)
async def public_chat(
    request: Request,
    response: Response,
    body: PublicChatRequest,
    session: AgentSession = Depends(get_agent_session),
    chat_service: ChatService = Depends(get_chat_service),
):
    """Chat with an agent from an external product.

    Authentication: per-agent public token (Authorization: Bearer apx_pub_...).
    The agent_id is determined by the token — it cannot be overridden in the body.

    Pass X-Apex-Session on subsequent requests to continue the same conversation.
    The session_id is echoed in the response body and the X-Apex-Session header.
    """
    conversation_id = body.conversation_id or uuid4()

    try:
        result = await chat_service.chat(
            agent_id=session.agent_id,
            user_message=body.message,
            organization_id=session.organization_id,
            principal=session.principal,
            conversation_id=conversation_id,
            attachments=[a.model_dump() for a in body.attachments] if body.attachments else None,
            source="api",
            token_id=session.token_id,
        )
    except ValueError as e:
        logger.warning("Public chat blocked: %s", e)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        logger.error("Public chat error: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Chat execution failed.",
        )

    response.headers["X-Apex-Session"] = session.session_id

    return PublicChatResponse(
        **result,
        session_id=session.session_id,
        conversation_id=conversation_id,
    )
