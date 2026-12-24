"""Webhook and WebhookDelivery models for outbound event notifications."""

from datetime import datetime
from typing import Optional
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from apex.models.base import BaseModel


class Webhook(BaseModel):
    """An operator-configured endpoint that receives signed HTTP events.

    The plaintext secret is returned once at creation and never stored —
    only the Fernet-encrypted form is persisted so the worker can recover
    it for HMAC signing.
    """

    __tablename__ = "webhooks"

    organization_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)

    # Fernet-encrypted HMAC secret. Decrypted by the worker before signing.
    secret_encrypted: Mapped[str] = mapped_column(Text, nullable=False)

    # JSONB list of subscribed event names e.g. ["conversation.ended", "agent.updated"]
    events: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)

    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # Incremented on delivery failure; auto-disable fires at 3.
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    last_delivery_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_failure_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class WebhookDelivery(BaseModel):
    """A single delivery attempt for one event to one webhook endpoint."""

    __tablename__ = "webhook_deliveries"

    webhook_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True),
        ForeignKey("webhooks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Denormalized for fast org-scoped queries without joining webhooks.
    organization_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    event: Mapped[str] = mapped_column(String(64), nullable=False)

    # Full signed payload envelope sent to the operator URL.
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)

    # "pending" | "delivered" | "failed"
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")

    response_code: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Truncated to 4096 chars before storage.
    response_body: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # Set by the retry logic; null when delivered or attempts exhausted.
    next_retry_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    delivered_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        # Retry poller: SELECT ... WHERE status='failed' AND next_retry_at <= now()
        Index("ix_webhook_deliveries_retry", "status", "next_retry_at"),
        # Org-scoped delivery list ordered by recency.
        Index("ix_webhook_deliveries_org_created", "organization_id", "created_at"),
    )
