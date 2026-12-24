"""add guardrail_config to agents

Revision ID: add_guardrail_config
Revises: add_self_querying_enabled
Create Date: 2026-06-12

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision: str = 'add_guardrail_config'
down_revision: Union[str, None] = 'add_self_querying_enabled'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'agents',
        sa.Column('guardrail_config', JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('agents', 'guardrail_config')
