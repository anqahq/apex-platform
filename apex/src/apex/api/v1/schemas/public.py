"""Schemas for the public runtime plane (/api/v1/public)."""

from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field

from apex.api.v1.schemas.chat import Attachment, ToolCallResponse, UsageResponse


class PublicAgentManifest(BaseModel):
    """Public-safe agent surface returned by the manifest endpoint.

    Excludes system message, tool config, guardrail config, and all secrets.
    """

    agent_id: UUID
    name: str
    description: Optional[str] = None
    accepted_mime_types: list[str] = []
    attachments_enabled: bool


class PublicChatRequest(BaseModel):
    """Body for POST /api/v1/public/chat."""

    message: str = Field(..., min_length=1, max_length=8000)
    conversation_id: Optional[UUID] = None
    attachments: list[Attachment] = Field(default_factory=list)


class PublicChatResponse(BaseModel):
    """Response from POST /api/v1/public/chat.

    Mirrors ChatResponse and adds session_id + conversation_id so the client can
    continue the conversation on the next turn.
    """

    id: str
    role: Literal["assistant"] = "assistant"
    content: str
    timestamp: str
    tool_calls: Optional[list[ToolCallResponse]] = None
    iterations: int
    usage: Optional[UsageResponse] = None
    low_confidence: bool = False
    session_id: str
    conversation_id: UUID
