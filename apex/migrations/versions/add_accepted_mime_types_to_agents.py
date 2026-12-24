"""add accepted_mime_types to agents

Revision ID: add_accepted_mime_types
Revises: a3f9b2c1d4e5
Create Date: 2026-06-11 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'add_accepted_mime_types'
down_revision: Union[str, None] = 'a3f9b2c1d4e5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'agents',
        sa.Column(
            'accepted_mime_types',
            postgresql.ARRAY(sa.String()),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column('agents', 'accepted_mime_types')
