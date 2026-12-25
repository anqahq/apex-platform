"""stored (encrypted) provider keys on connections; connections:view for built-in roles

Revision ID: c5f2b8d3e107
Revises: b4e9a1c7d205
Create Date: 2026-12-28 00:00:00.000000

Existing connections keep their auth_type (env | none). Built-in roles stored in the
``roles`` table get ``connections:view`` (admin already has ``*``).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c5f2b8d3e107"
down_revision: Union[str, None] = "b4e9a1c7d205"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("connections", sa.Column("api_key_encrypted", sa.Text(), nullable=True))
    op.add_column("connections", sa.Column("api_key_last4", sa.String(8), nullable=True))
    op.add_column("connections", sa.Column("key_updated_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("connections", sa.Column("key_updated_by", sa.UUID(), nullable=True))
    op.add_column("connections", sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "connections",
        sa.Column("key_status", sa.String(20), nullable=False, server_default="unknown"),
    )
    op.execute(
        "UPDATE roles SET permissions = permissions || '[\"connections:view\"]'::jsonb "
        "WHERE is_system = true AND name IN ('agent_builder', 'analyst') "
        "AND NOT permissions ? 'connections:view'"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE roles SET permissions = permissions - 'connections:view' "
        "WHERE is_system = true AND name IN ('agent_builder', 'analyst')"
    )
    for col in ("key_status", "last_used_at", "key_updated_by", "key_updated_at", "api_key_last4", "api_key_encrypted"):
        op.drop_column("connections", col)
