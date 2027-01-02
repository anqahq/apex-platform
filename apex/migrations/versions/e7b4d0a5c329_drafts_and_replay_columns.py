"""agent drafts and replay columns

Revision ID: e7b4d0a5c329
Revises: d6a3c9e4f218
Create Date: 2027-01-03 00:00:00.000000

Columns for the quality-loop epic (drafts, suite replay, run targets). All nullable or defaulted,
so existing rows stay valid. Downgrade drops them (draft and replay data is lost).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e7b4d0a5c329"
down_revision: Union[str, None] = "d6a3c9e4f218"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("agents", sa.Column("draft_config", postgresql.JSONB(), nullable=True))
    op.add_column(
        "test_suites",
        sa.Column("run_on_change", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("evaluation_runs", sa.Column("target", sa.String(length=32), nullable=True))
    op.add_column(
        "evaluation_runs", sa.Column("agent_version_number", sa.Integer(), nullable=True)
    )
    op.add_column(
        "evaluation_scores", sa.Column("replayed_messages", postgresql.JSONB(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("evaluation_scores", "replayed_messages")
    op.drop_column("evaluation_runs", "agent_version_number")
    op.drop_column("evaluation_runs", "target")
    op.drop_column("test_suites", "run_on_change")
    op.drop_column("agents", "draft_config")
