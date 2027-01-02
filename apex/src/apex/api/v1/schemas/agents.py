"""Agent request/response schemas."""

from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field


class ConnectionInfo(BaseModel):
    """Schema for connection information (embedded)."""

    id: UUID
    name: str
    provider: str
    connection_type: str

    class Config:
        from_attributes = True


class ModelRefInfo(BaseModel):
    """Schema for model reference information (embedded)."""

    id: UUID
    name: str
    runtime_id: str
    connection: ConnectionInfo

    class Config:
        from_attributes = True


class AgentCreate(BaseModel):
    """Schema for creating an agent."""

    name: str = Field(..., min_length=1, max_length=255, description="Agent name")
    description: Optional[str] = Field(None, description="Optional agent description")
    model_ref_id: UUID = Field(..., description="Model reference ID to run this agent against")
    system_message: Optional[str] = Field(None, description="System message for the agent")
    max_iterations: int = Field(10, ge=1, le=50, description="Maximum tool-calling iterations")
    temperature: Optional[float] = Field(None, ge=0.0, le=2.0, description="Model temperature")
    max_tokens: Optional[int] = Field(None, ge=1, description="Maximum tokens in response")
    config: Optional[dict] = Field(default_factory=dict, description="Additional agent configuration")
    tool_ids: Optional[list[UUID]] = Field(
        default_factory=list, description="List of tool IDs to attach to the agent"
    )
    knowledge_base_ids: Optional[list[UUID]] = Field(default_factory=list, description="KB IDs to attach as RAG tools")
    self_querying_enabled: bool = Field(False, description="Enable metadata-aware RAG retrieval")
    accepted_mime_types: Optional[list[str]] = Field(
        None,
        description="MIME types accepted as chat attachments. None = attachments disabled.",
        examples=[["image/jpeg", "image/png", "application/pdf"]],
    )
    guardrail_config: Optional[dict] = Field(
        None,
        description="Guardrail configuration (prompt injection, off-topic, length limits, confidence signal).",
    )
    pii_config: Optional[dict] = Field(
        None,
        description="PII detection/redaction config (enterprise). Keys: input_action, output_action, categories, custom_patterns.",
    )


class AgentUpdate(BaseModel):
    """Schema for updating an agent."""

    name: Optional[str] = Field(None, min_length=1, max_length=255, description="Agent name")
    description: Optional[str] = Field(None, description="Optional agent description")
    model_ref_id: Optional[UUID] = Field(None, description="Model reference ID")
    system_message: Optional[str] = Field(None, description="System message for the agent")
    max_iterations: Optional[int] = Field(None, ge=1, le=50, description="Maximum tool-calling iterations")
    temperature: Optional[float] = Field(None, ge=0.0, le=2.0, description="Model temperature")
    max_tokens: Optional[int] = Field(None, ge=1, description="Maximum tokens in response")
    config: Optional[dict] = Field(None, description="Additional agent configuration")
    tool_ids: Optional[list[UUID]] = Field(None, description="List of tool IDs to attach to the agent")
    knowledge_base_ids: Optional[list[UUID]] = Field(None, description="KB IDs to attach as RAG tools (replaces existing)")
    self_querying_enabled: Optional[bool] = Field(None, description="Enable metadata-aware RAG retrieval")
    accepted_mime_types: Optional[list[str]] = Field(
        None,
        description="MIME types accepted as chat attachments. None = attachments disabled.",
        examples=[["image/jpeg", "image/png", "application/pdf"]],
    )
    guardrail_config: Optional[dict] = Field(
        None,
        description="Guardrail configuration (prompt injection, off-topic, length limits, confidence signal).",
    )
    pii_config: Optional[dict] = Field(
        None,
        description="PII detection/redaction config (enterprise). Keys: input_action, output_action, categories, custom_patterns.",
    )


class ToolInfo(BaseModel):
    """Schema for tool information in agent response."""

    id: UUID
    name: str
    description: Optional[str] = None
    tool_type: str

    class Config:
        from_attributes = True


class PublicTokenCreate(BaseModel):
    """Body for POST /agents/{id}/public-tokens."""

    name: str = Field(..., min_length=1, max_length=255)
    allowed_origins: list[str] = Field(default_factory=list, description="Allowed CORS origins. Empty = any.")
    rate_limit_per_min: Optional[int] = Field(None, ge=1, description="Per-minute request cap for this token.")


class PublicTokenResponse(BaseModel):
    """Safe representation of an AgentPublicToken (no plaintext, no hash)."""

    id: UUID
    agent_id: UUID
    name: str
    token_prefix: str
    allowed_origins: list[str]
    rate_limit_per_min: Optional[int]
    enabled: bool
    last_used_at: Optional[str]
    revoked_at: Optional[str]
    created_at: str

    class Config:
        from_attributes = True


class PublicTokenCreateResponse(PublicTokenResponse):
    """Response from token creation — includes plaintext shown exactly once."""

    plaintext_token: str


class AgentConfigSnapshot(BaseModel):
    """Snapshot shape shared by agent versions and drafts (see AgentService._snapshot_config)."""

    system_message: Optional[str] = None
    model_ref_id: UUID
    tool_ids: list[UUID] = Field(default_factory=list)
    knowledge_base_ids: list[UUID] = Field(default_factory=list)
    guardrail_config: Optional[dict] = None
    pii_config: Optional[dict] = None
    max_iterations: int = Field(10, ge=1, le=50)
    temperature: Optional[float] = Field(None, ge=0.0, le=2.0)
    max_tokens: Optional[int] = Field(None, ge=1)
    config: Optional[dict] = None
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = None
    self_querying_enabled: Optional[bool] = None
    accepted_mime_types: Optional[list[str]] = None


class DraftShipRequest(BaseModel):
    note: Optional[str] = Field(None, max_length=500)


class AgentVersionResponse(BaseModel):
    """Schema for an agent version snapshot."""

    id: UUID
    agent_id: UUID
    version_number: int
    created_by_user_id: Optional[UUID] = None
    config: dict
    note: Optional[str] = None
    created_at: str

    class Config:
        from_attributes = True


class AgentResponse(BaseModel):
    """Schema for agent response."""

    id: UUID
    name: str
    description: Optional[str] = None
    model_ref_id: UUID
    model_ref: Optional[ModelRefInfo] = None
    system_message: Optional[str] = None
    max_iterations: int
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None
    config: Optional[dict] = None
    is_default: bool = False
    organization_id: UUID
    tools: list[ToolInfo] = Field(default_factory=list, description="List of tools attached to agent")
    knowledge_base_ids: list[UUID] = Field(default_factory=list)
    self_querying_enabled: bool = False
    accepted_mime_types: Optional[list[str]] = None
    guardrail_config: Optional[dict] = None
    pii_config: Optional[dict] = None
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True
