"""add jobs (type, created_at) and organization_id indexes

Revision ID: c3d8e5f1a002
Revises: b7c2d9e4f001
Create Date: 2026-12-25 00:00:01

"""
from typing import Sequence, Union

from alembic import op

revision: str = "c3d8e5f1a002"
down_revision: Union[str, None] = "b7c2d9e4f001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index("ix_jobs_type_created_at", "jobs", ["type", "created_at"], unique=False)
    op.create_index("ix_jobs_organization_id", "jobs", ["organization_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_jobs_organization_id", table_name="jobs")
    op.drop_index("ix_jobs_type_created_at", table_name="jobs")
