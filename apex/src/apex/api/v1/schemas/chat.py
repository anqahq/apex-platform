"""Chat request/response schemas."""

from typing import Any, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

_ALLOWED_MIME_TYPES = frozenset({
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
    "application/pdf",
})


class Attachment(BaseModel):
    filename: str = Field(..., min_length=1)
    media_type: str
    data: str = Field(..., min_length=1, description="Base64-encoded file content")

    @field_validator("media_type")
    @classmethod
    def validate_media_type(cls, v: str) -> str:
        if v not in _ALLOWED_MIME_TYPES:
            raise ValueError(f"Unsupported media type '{v}'. Allowed: {sorted(_ALLOWED_MIME_TYPES)}")
        return v


class ChatRequest(BaseModel):
    """Chat request schema."""

    message: str = Field(..., min_length=1, max_length=8000, description="User message")
    conversation_id: Optional[UUID] = Field(None, description="Optional conversation ID for continuing a conversation")
    attachments: list[Attachment] = Field(default_factory=list, description="Optional file attachments")


class ToolCallResponse(BaseModel):
    """Tool call information in response."""

    id: str
    name: str  # function.name
    arguments: dict[str, Any]  # function.arguments
    result: Optional[Any] = None  # Tool execution result (if available)


class UsageResponse(BaseModel):
    """Token usage information."""

    input_tokens: int
    output_tokens: int
    total_tokens: Optional[int] = None
    cache_read_tokens: Optional[int] = None
    cache_creation_tokens: Optional[int] = None


class ChatResponse(BaseModel):
    """Chat endpoint response."""

    # Main message (matches frontend Message type)
    id: str
    role: Literal["assistant"] = "assistant"
    content: str
    timestamp: str  # ISO format
    tool_calls: Optional[list[ToolCallResponse]] = None

    # Additional metadata
    iterations: int
    usage: Optional[UsageResponse] = None
    low_confidence: bool = False
    conversation_id: Optional[str] = Field(
        None, description="The conversation this turn belongs to: the one sent, else a new one"
    )


class ConversationStateMetadataResponse(BaseModel):
    """Metadata for conversation state (Redis debug)."""

    conversation_id: str
    principal: str
    agent_id: str
    created_at: str
    last_activity_at: str
    message_count: int


class ConversationStateResponse(BaseModel):
    """Conversation state as stored in Redis (for debug panel)."""

    messages: list[dict[str, Any]] = Field(default_factory=list)
    metadata: ConversationStateMetadataResponse
