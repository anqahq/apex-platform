"""add self_querying_enabled to agents

Revision ID: add_self_querying_enabled
Revises: fbe1ce11aa48
Create Date: 2026-06-12

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'add_self_querying_enabled'
down_revision: Union[str, None] = 'add_accepted_mime_types'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'agents',
        sa.Column('self_querying_enabled', sa.Boolean(), nullable=False, server_default='false'),
    )


def downgrade() -> None:
    op.drop_column('agents', 'self_querying_enabled')
