"""phase 3.6 retention_policies

Revision ID: c375a36f34b8
Revises: 311fe6511197
Create Date: 2026-06-26 00:44:18.702483

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c375a36f34b8"
down_revision: Union[str, None] = "311fe6511197"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "retention_policies",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("retain_conversations_days", sa.Integer(), nullable=True),
        sa.Column("retain_audit_logs_days", sa.Integer(), nullable=True),
        sa.Column("retain_eval_scores_days", sa.Integer(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", name="uq_retention_policies_organization_id"),
    )
    op.create_index(
        op.f("ix_retention_policies_organization_id"),
        "retention_policies",
        ["organization_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_retention_policies_organization_id"), table_name="retention_policies")
    op.drop_table("retention_policies")
