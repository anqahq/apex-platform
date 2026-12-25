"""Durable conversation state (messages + metadata) for session chat."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from apex.models.base import BaseModel


class ConversationStateRecord(BaseModel):
    __tablename__ = "conversation_states"
    __table_args__ = (
        UniqueConstraint("principal", "conversation_id", name="uq_conversation_states_principal_conversation"),
        Index("ix_conversation_states_last_activity_at", "last_activity_at"),
        Index("ix_conversation_states_agent_id", "agent_id"),
    )

    principal: Mapped[str] = mapped_column(String(255), nullable=False)
    conversation_id: Mapped[UUID] = mapped_column(PostgresUUID(as_uuid=True), nullable=False)
    agent_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True), ForeignKey("agents.id", ondelete="CASCADE"), nullable=False
    )
    messages: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    message_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_activity_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
