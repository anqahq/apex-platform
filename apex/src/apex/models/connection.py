"""Connection models (inference/training endpoints)."""

from typing import TYPE_CHECKING, Optional
from uuid import UUID

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, JSON, String, Text
from sqlalchemy.dialects.postgresql import UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from apex.models.base import BaseModel

if TYPE_CHECKING:
    from apex.models.model_ref import ModelRef


class Connection(BaseModel):
    """Connection to an external model runtime (vendor API or self-hosted endpoint)."""

    __tablename__ = "connections"

    name: Mapped[str] = mapped_column(String(255), nullable=False)

    # vendor_api | openai_compatible
    connection_type: Mapped[str] = mapped_column(String(50), nullable=False)

    # openai | anthropic | groq | openai_compatible | azure_openai | ollama (legacy)
    provider: Mapped[str] = mapped_column(String(50), nullable=False, index=True)

    # Only relevant for self-hosted or custom endpoints (and some vendors via proxies)
    base_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    # env | stored | bearer | none
    auth_type: Mapped[str] = mapped_column(String(50), nullable=False)
    api_key_env_var: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # Fernet ciphertext of the pasted provider key (auth_type == "stored"); never serialised
    api_key_encrypted: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    api_key_last4: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    key_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    key_updated_by: Mapped[Optional[UUID]] = mapped_column(PostgresUUID(as_uuid=True), nullable=True)
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # ok | rejected | unknown
    key_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="unknown", server_default="unknown"
    )

    config: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, default=dict)

    organization_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Relationships
    model_refs: Mapped[list["ModelRef"]] = relationship(
        "ModelRef",
        back_populates="connection",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<Connection(id={self.id}, name={self.name}, type={self.connection_type}, provider={self.provider})>"

