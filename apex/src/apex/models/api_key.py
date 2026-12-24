"""ApiKey — org-scoped credential for control-plane programmatic access."""

from datetime import datetime
from typing import Optional
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB, UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from apex.models.base import BaseModel


class ApiKey(BaseModel):
    """A revocable org-scoped API key for machine-to-machine control-plane access.

    Distinct from AgentPublicToken (Phase 1.5): an API key resolves to an org
    member-equivalent principal with scopes; a public token resolves to an
    anonymous AgentSession. Do not conflate them.

    The plaintext key is returned once at creation and never stored. Only the
    bcrypt hash (defense-in-depth) and the HMAC-SHA256 fast hash (indexed,
    O(1) per-request lookup) are persisted.
    """

    __tablename__ = "api_keys"

    organization_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)

    # Display-only prefix (first 8 chars of the random portion). Never secret.
    key_prefix: Mapped[str] = mapped_column(String(16), nullable=False)

    # bcrypt hash — defense-in-depth / one-time verify (slow by design).
    key_hash: Mapped[str] = mapped_column(String(255), nullable=False)

    # HMAC-SHA256 hash — indexed; used for the per-request lookup hot path.
    key_fast_hash: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )

    scopes: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)

    last_used_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
