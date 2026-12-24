"""Add status columns to documents for async embedding pipeline.

Revision ID: add_doc_ingest_status
Revises: add_user_invite_token
Create Date: 2026-04-12

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "add_doc_ingest_status"
down_revision: Union[str, None] = "add_user_invite_token"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("status", sa.String(32), nullable=False, server_default="ready"),
    )
    op.add_column(
        "documents",
        sa.Column("status_message", sa.Text(), nullable=True),
    )
    op.create_index("ix_documents_status", "documents", ["status"])


def downgrade() -> None:
    op.drop_index("ix_documents_status", table_name="documents")
    op.drop_column("documents", "status_message")
    op.drop_column("documents", "status")
