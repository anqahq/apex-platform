"""OrgQuota model — per-org monthly usage limits."""

from typing import Optional
from uuid import UUID

from sqlalchemy import BigInteger, ForeignKey, Integer, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from apex.models.base import BaseModel


class OrgQuota(BaseModel):
    __tablename__ = "org_quotas"

    organization_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    monthly_token_limit: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    monthly_request_limit: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    alert_threshold_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=80)

    __table_args__ = (
        UniqueConstraint("organization_id", name="uq_org_quotas_organization_id"),
    )
