"""AgentPublicToken — per-agent credential for the public runtime plane."""

from datetime import datetime
from typing import Optional
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from apex.models.base import BaseModel


class AgentPublicToken(BaseModel):
    """A revocable credential bound to exactly one agent.

    One org may issue many tokens per agent (one per product, environment, or
    embedding domain). The plaintext token is returned once at creation and
    never stored — only the bcrypt hash (for one-time portal verify) and the
    HMAC-SHA256 fast hash (for per-request lookup) are persisted.
    """

    __tablename__ = "agent_public_tokens"

    agent_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True),
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    organization_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)

    # Display-only prefix (first 8 chars of the random portion). Never secret.
    token_prefix: Mapped[str] = mapped_column(String(16), nullable=False)

    # bcrypt hash — used only for one-time portal verify (slow by design).
    token_hash: Mapped[str] = mapped_column(String(255), nullable=False)

    # HMAC-SHA256 hash — indexed; used for the per-request lookup hot path.
    token_fast_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)

    # CORS / domain binding. Empty list = any origin (permissive, discouraged).
    allowed_origins: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)

    # Per-token overrides; None means fall back to the agent/org/system default.
    rate_limit_per_min: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    monthly_token_cap: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_used_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
