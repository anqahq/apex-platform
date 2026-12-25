"""add embedding_meta (embedding model of the stored vectors)

Revision ID: b4e9a1c7d205
Revises: a7c1e4f2b9d3
Create Date: 2026-12-27 00:00:00.000000

Existing installs that already hold vectors are seeded with the previous default model
(all-MiniLM-L6-v2). If you ran another model, correct the row or run
``python -m apex.cli.reembed --all``.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b4e9a1c7d205"
down_revision: Union[str, None] = "a7c1e4f2b9d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "embedding_meta",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value", sa.String(255), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.execute(
        "INSERT INTO embedding_meta (key, value) "
        "SELECT 'embedding_model', 'all-MiniLM-L6-v2' "
        "WHERE EXISTS (SELECT 1 FROM vector_embeddings)"
    )


def downgrade() -> None:
    op.drop_table("embedding_meta")
