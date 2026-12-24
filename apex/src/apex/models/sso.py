"""SsoConfig model — per-org SAML SSO configuration."""

from typing import TYPE_CHECKING, Optional
from uuid import UUID

from sqlalchemy import Boolean, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from apex.models.base import BaseModel

if TYPE_CHECKING:
    from apex.models.user import Organization

_DEFAULT_ATTR_MAP = {
    "email": "email",
    "first_name": "first_name",
    "last_name": "last_name",
    "role": "role",
}


class SsoConfig(BaseModel):
    __tablename__ = "sso_configs"
    __table_args__ = (UniqueConstraint("organization_id", name="uq_sso_configs_org"),)

    organization_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # okta | azure_ad | google | generic_saml
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    # Exactly one of metadata_url / metadata_xml must be set — enforced in the service.
    metadata_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    metadata_xml: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # SP entity_id and acs_url are derived once from settings.public_base_url + org.slug
    # and stored here so the metadata endpoint and assertion validation share one source.
    entity_id: Mapped[str] = mapped_column(String(512), nullable=False)
    acs_url: Mapped[str] = mapped_column(String(512), nullable=False)
    attribute_mapping: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=lambda: dict(_DEFAULT_ATTR_MAP)
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    force_sso: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    organization: Mapped["Organization"] = relationship("Organization")
