"""add name to evaluation_runs

Revision ID: fbe1ce11aa48
Revises: add_doc_ingest_status
Create Date: 2026-06-08 19:35:35.580262

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'fbe1ce11aa48'
down_revision: Union[str, None] = 'add_doc_ingest_status'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('evaluation_runs', sa.Column('name', sa.String(length=255), nullable=True))


def downgrade() -> None:
    op.drop_column('evaluation_runs', 'name')
