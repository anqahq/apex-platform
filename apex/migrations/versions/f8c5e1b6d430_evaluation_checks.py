"""evaluation checks

Revision ID: f8c5e1b6d430
Revises: e7b4d0a5c329
Create Date: 2027-01-04 00:00:00.000000

Pass/fail gates: a target run compared with a baseline run. Downgrade drops the table.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f8c5e1b6d430"
down_revision: Union[str, None] = "e7b4d0a5c329"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _fk(column: str, table: str, ondelete: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint([column], [f"{table}.id"], ondelete=ondelete)


def upgrade() -> None:
    op.create_table(
        "evaluation_checks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("test_suite_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("target", sa.String(length=32), nullable=False),
        sa.Column("target_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("baseline_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("thresholds", sa.JSON(), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        _fk("organization_id", "organizations", "CASCADE"),
        _fk("test_suite_id", "test_suites", "CASCADE"),
        _fk("agent_id", "agents", "SET NULL"),
        _fk("target_run_id", "evaluation_runs", "CASCADE"),
        _fk("baseline_run_id", "evaluation_runs", "CASCADE"),
    )
    for column in ("organization_id", "test_suite_id", "target_run_id", "baseline_run_id"):
        op.create_index(f"ix_evaluation_checks_{column}", "evaluation_checks", [column])


def downgrade() -> None:
    op.drop_table("evaluation_checks")
