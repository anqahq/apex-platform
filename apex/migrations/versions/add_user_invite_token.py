"""Add invite_token to users table.

Revision ID: add_user_invite_token
Revises: add_agent_is_default
Create Date: 2026-03-11

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "add_user_invite_token"
down_revision: Union[str, None] = "add_agent_is_default"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('invite_token', sa.String(255), nullable=True))
    op.create_index('ix_users_invite_token', 'users', ['invite_token'], unique=True)


def downgrade() -> None:
    op.drop_index('ix_users_invite_token', table_name='users')
    op.drop_column('users', 'invite_token')
