"""Add chat_events table for monitoring.

Revision ID: add_chat_events_table
Revises: add_saved_conv_id_to_scores
Create Date: 2026-06-09

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID as PGUUID

revision: str = "add_chat_events_table"
down_revision: Union[str, None] = "add_saved_conv_id_to_scores"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "chat_events",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
        sa.Column("organization_id", PGUUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_id", PGUUID(as_uuid=True), sa.ForeignKey("agents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("conversation_id", sa.String(255), nullable=True),
        sa.Column("input_tokens", sa.Integer, nullable=True),
        sa.Column("output_tokens", sa.Integer, nullable=True),
        sa.Column("total_tokens", sa.Integer, nullable=True),
        sa.Column("tool_names", sa.JSON, nullable=True),
        sa.Column("tool_call_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("duration_ms", sa.Integer, nullable=True),
        sa.Column("success", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("error_message", sa.Text, nullable=True),
    )
    op.create_index("ix_chat_events_organization_id", "chat_events", ["organization_id"])
    op.create_index("ix_chat_events_agent_id", "chat_events", ["agent_id"])
    op.create_index("ix_chat_events_conversation_id", "chat_events", ["conversation_id"])
    op.create_index("ix_chat_events_created_at", "chat_events", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_chat_events_created_at", "chat_events")
    op.drop_index("ix_chat_events_conversation_id", "chat_events")
    op.drop_index("ix_chat_events_agent_id", "chat_events")
    op.drop_index("ix_chat_events_organization_id", "chat_events")
    op.drop_table("chat_events")
