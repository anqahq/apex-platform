"""Connection request/response schemas."""

from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from pydantic import BaseModel, Field, SecretStr


class ConnectionCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    connection_type: str = Field(..., min_length=1, max_length=50)  # vendor_api | openai_compatible
    provider: str = Field(
        ...,
        min_length=1,
        max_length=50,
    )  # openai | anthropic | groq | openrouter | openai_compatible | azure_openai | ollama (legacy)
    base_url: Optional[str] = Field(None, max_length=500)
    auth_type: str = Field(..., min_length=1, max_length=50)  # env | stored | bearer | none
    api_key_env_var: Optional[str] = Field(None, max_length=255)
    api_key: Optional[SecretStr] = Field(None, min_length=1, max_length=2000, repr=False)  # write-only
    config: Optional[dict] = Field(default_factory=dict)
    default_model: Optional[str] = Field(None, min_length=1, max_length=255, pattern=r"\S")  # also creates the ModelRef


class ConnectionUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    connection_type: Optional[str] = Field(None, min_length=1, max_length=50)
    provider: Optional[str] = Field(None, min_length=1, max_length=50)
    base_url: Optional[str] = Field(None, max_length=500)
    auth_type: Optional[str] = Field(None, min_length=1, max_length=50)
    api_key_env_var: Optional[str] = Field(None, max_length=255)
    api_key: Optional[SecretStr] = Field(None, min_length=1, max_length=2000, repr=False)  # write-only
    config: Optional[dict] = Field(None)


class ConnectionResponse(BaseModel):
    id: UUID
    name: str
    connection_type: str
    provider: str
    base_url: Optional[str] = None
    auth_type: str
    api_key_env_var: Optional[str] = None
    api_key_last4: Optional[str] = None
    key_updated_at: Optional[datetime] = None
    key_updated_by: Optional[UUID] = None
    last_used_at: Optional[datetime] = None
    key_status: str = "unknown"
    config: Optional[dict] = None
    default_model_ref_id: Optional[UUID] = None
    organization_id: UUID
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True


def connection_response(conn: Any) -> ConnectionResponse:
    """Safe response shape of a connection (never the key or its ciphertext)."""
    return ConnectionResponse(
        id=conn.id,
        name=conn.name,
        connection_type=conn.connection_type,
        provider=conn.provider,
        base_url=conn.base_url,
        auth_type=conn.auth_type,
        api_key_env_var=conn.api_key_env_var,
        api_key_last4=conn.api_key_last4,
        key_updated_at=conn.key_updated_at,
        key_updated_by=conn.key_updated_by,
        last_used_at=conn.last_used_at,
        key_status=conn.key_status or "unknown",
        config=conn.config,
        organization_id=conn.organization_id,
        created_at=conn.created_at.isoformat(),
        updated_at=conn.updated_at.isoformat(),
    )


class ConnectionTestRequest(BaseModel):
    """Unsaved connection settings to check. ``api_key`` is write-only."""

    provider: str = Field(..., min_length=1, max_length=50)
    connection_type: Optional[str] = Field(None, max_length=50)
    base_url: Optional[str] = Field(None, max_length=500)
    api_key: Optional[SecretStr] = Field(None, max_length=2000, repr=False)
    api_key_env_var: Optional[str] = Field(None, max_length=255)
    api_version: Optional[str] = Field(None, max_length=50)


class ConnectionTestResponse(BaseModel):
    ok: bool
    model_count: Optional[int] = None
    error: Optional[str] = None


class ProviderModel(BaseModel):
    id: str
    name: Optional[str] = None
