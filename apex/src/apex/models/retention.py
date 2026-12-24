"""RetentionPolicy model — per-org data-retention configuration."""

from typing import Optional
from uuid import UUID

from sqlalchemy import Boolean, ForeignKey, Integer, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from apex.models.base import BaseModel


class RetentionPolicy(BaseModel):
    __tablename__ = "retention_policies"

    organization_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    retain_conversations_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    retain_audit_logs_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    retain_eval_scores_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (
        UniqueConstraint("organization_id", name="uq_retention_policies_organization_id"),
    )
