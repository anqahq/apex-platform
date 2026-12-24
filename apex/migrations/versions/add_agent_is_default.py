"""Add is_default to agents table.

Revision ID: add_agent_is_default
Revises: add_messages_saved_conv
Create Date: 2026-03-11

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "add_agent_is_default"
down_revision: Union[str, None] = "add_messages_saved_conv"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('agents', sa.Column('is_default', sa.Boolean(), nullable=False, server_default=sa.text('false')))


def downgrade() -> None:
    op.drop_column('agents', 'is_default')
