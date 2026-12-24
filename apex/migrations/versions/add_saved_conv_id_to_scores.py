"""add saved_conversation_id to evaluation_scores

Revision ID: add_saved_conv_id_to_scores
Revises: fbe1ce11aa48
Create Date: 2026-06-08
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "add_saved_conv_id_to_scores"
down_revision: Union[str, None] = "fbe1ce11aa48"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "evaluation_scores",
        sa.Column("saved_conversation_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_index(
        "ix_evaluation_scores_saved_conversation_id",
        "evaluation_scores",
        ["saved_conversation_id"],
        unique=False,
    )
    op.create_foreign_key(
        "fk_evaluation_scores_saved_conversation_id",
        "evaluation_scores",
        "saved_conversations",
        ["saved_conversation_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_evaluation_scores_saved_conversation_id",
        "evaluation_scores",
        type_="foreignkey",
    )
    op.drop_index("ix_evaluation_scores_saved_conversation_id", table_name="evaluation_scores")
    op.drop_column("evaluation_scores", "saved_conversation_id")
