"""add full-text column to vector_embeddings

Revision ID: a7c1e4f2b9d3
Revises: c3d8e5f1a002
Create Date: 2026-12-26 00:00:00.000000

WARNING: adding a STORED generated column rewrites the whole vector_embeddings
table under an ACCESS EXCLUSIVE lock (all reads and writes, i.e. search and
embedding, block until it finishes), and the GIN build then scans it again.
Fine for small installs; on large tables plan downtime (stop the API and worker).

The text-search config ('english') must match apex.storage.pgvector_store.FTS_CONFIG.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "a7c1e4f2b9d3"
down_revision: Union[str, None] = "c3d8e5f1a002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE vector_embeddings ADD COLUMN content_tsv tsvector "
        "GENERATED ALWAYS AS (to_tsvector('english', content)) STORED"
    )
    op.execute(
        "CREATE INDEX ix_vector_embeddings_content_tsv "
        "ON vector_embeddings USING gin (content_tsv)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_vector_embeddings_content_tsv")
    op.execute("ALTER TABLE vector_embeddings DROP COLUMN IF EXISTS content_tsv")
