"""add conversation_states table

Revision ID: b7c2d9e4f001
Revises: a5e1b0c7d001
Create Date: 2026-12-25 00:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "b7c2d9e4f001"
down_revision: Union[str, None] = "a5e1b0c7d001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "conversation_states",
        sa.Column("principal", sa.String(length=255), nullable=False),
        sa.Column("conversation_id", sa.UUID(), nullable=False),
        sa.Column("agent_id", sa.UUID(), nullable=False),
        sa.Column("messages", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("message_count", sa.Integer(), nullable=False),
        sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "principal", "conversation_id", name="uq_conversation_states_principal_conversation"
        ),
    )
    op.create_index(
        "ix_conversation_states_last_activity_at", "conversation_states", ["last_activity_at"], unique=False
    )
    op.create_index("ix_conversation_states_agent_id", "conversation_states", ["agent_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_conversation_states_agent_id", table_name="conversation_states")
    op.drop_index("ix_conversation_states_last_activity_at", table_name="conversation_states")
    op.drop_table("conversation_states")
