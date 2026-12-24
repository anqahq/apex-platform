"""add sso_configs table

Revision ID: add_sso_configs
Revises: d26423c772a8
Create Date: 2026-06-18 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'add_sso_configs'
down_revision: Union[str, None] = 'fd8fa164e77b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'sso_configs',
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column('provider', sa.String(length=50), nullable=False),
        sa.Column('metadata_url', sa.Text(), nullable=True),
        sa.Column('metadata_xml', sa.Text(), nullable=True),
        sa.Column('entity_id', sa.String(length=512), nullable=False),
        sa.Column('acs_url', sa.String(length=512), nullable=False),
        sa.Column('attribute_mapping', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.Column('force_sso', sa.Boolean(), nullable=False),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('organization_id', name='uq_sso_configs_org'),
    )
    op.create_index(
        op.f('ix_sso_configs_organization_id'),
        'sso_configs',
        ['organization_id'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_sso_configs_organization_id'), table_name='sso_configs')
    op.drop_table('sso_configs')
