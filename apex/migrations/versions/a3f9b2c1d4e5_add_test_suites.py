"""add test_suites table and test_suite_id on evaluation_runs

Revision ID: a3f9b2c1d4e5
Revises: fbe1ce11aa48
Create Date: 2026-06-10 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a3f9b2c1d4e5"
down_revision: Union[str, None] = "add_chat_events_table"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "test_suites",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "saved_conversation_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["agent_id"], ["agents.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_test_suites_organization_id", "test_suites", ["organization_id"])
    op.create_index("ix_test_suites_agent_id", "test_suites", ["agent_id"])
    op.create_index(
        "ix_test_suites_org_created", "test_suites", ["organization_id", "created_at"]
    )

    op.add_column(
        "evaluation_runs",
        sa.Column("test_suite_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_index(
        "ix_evaluation_runs_test_suite_id", "evaluation_runs", ["test_suite_id"]
    )
    op.create_foreign_key(
        "fk_evaluation_runs_test_suite_id",
        "evaluation_runs",
        "test_suites",
        ["test_suite_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_evaluation_runs_test_suite_id", "evaluation_runs", type_="foreignkey"
    )
    op.drop_index("ix_evaluation_runs_test_suite_id", table_name="evaluation_runs")
    op.drop_column("evaluation_runs", "test_suite_id")

    op.drop_index("ix_test_suites_org_created", table_name="test_suites")
    op.drop_index("ix_test_suites_agent_id", table_name="test_suites")
    op.drop_index("ix_test_suites_organization_id", table_name="test_suites")
    op.drop_table("test_suites")
