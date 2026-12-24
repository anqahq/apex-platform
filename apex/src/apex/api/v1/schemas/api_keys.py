"""Schemas for org API key endpoints."""

from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

VALID_API_KEY_SCOPES = {
    "agents:read",
    "agents:write",
    "knowledge:read",
    "knowledge:write",
    "evaluation:read",
    "evaluation:write",
    "chat:send",
    "monitoring:read",
    "*",
}


class ApiKeyCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    scopes: list[str] = Field(default_factory=lambda: ["*"])
    expires_at: Optional[datetime] = None

    @field_validator("scopes")
    @classmethod
    def validate_scopes(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("At least one scope is required")
        invalid = set(v) - VALID_API_KEY_SCOPES
        if invalid:
            raise ValueError(f"Invalid scopes: {', '.join(sorted(invalid))}")
        return v


class ApiKeyResponse(BaseModel):
    id: UUID
    name: str
    key_prefix: str
    scopes: list[str]
    last_used_at: Optional[str]
    expires_at: Optional[str]
    revoked_at: Optional[str]
    created_at: str


class ApiKeyCreateResponse(ApiKeyResponse):
    plaintext_key: str  # shown once on creation; never retrievable again
