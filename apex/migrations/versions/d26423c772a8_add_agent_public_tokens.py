"""add agent_public_tokens

Revision ID: d26423c772a8
Revises: add_agent_schedules
Create Date: 2026-06-13 20:09:39.562588

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'd26423c772a8'
down_revision: Union[str, None] = 'add_agent_schedules'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'agent_public_tokens',
        sa.Column('agent_id', sa.UUID(), nullable=False),
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('token_prefix', sa.String(length=16), nullable=False),
        sa.Column('token_hash', sa.String(length=255), nullable=False),
        sa.Column('token_fast_hash', sa.String(length=64), nullable=False),
        sa.Column('allowed_origins', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('rate_limit_per_min', sa.Integer(), nullable=True),
        sa.Column('monthly_token_cap', sa.Integer(), nullable=True),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.Column('last_used_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['agent_id'], ['agents.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_agent_public_tokens_agent_id'), 'agent_public_tokens', ['agent_id'], unique=False)
    op.create_index(op.f('ix_agent_public_tokens_organization_id'), 'agent_public_tokens', ['organization_id'], unique=False)
    op.create_index(op.f('ix_agent_public_tokens_token_fast_hash'), 'agent_public_tokens', ['token_fast_hash'], unique=True)

    op.add_column('chat_events', sa.Column('source', sa.String(length=32), nullable=True))
    op.add_column('chat_events', sa.Column('token_id', sa.UUID(), nullable=True))
    op.create_index(op.f('ix_chat_events_source'), 'chat_events', ['source'], unique=False)
    op.create_index(op.f('ix_chat_events_token_id'), 'chat_events', ['token_id'], unique=False)
    op.create_foreign_key(
        'fk_chat_events_token_id',
        'chat_events', 'agent_public_tokens',
        ['token_id'], ['id'],
        ondelete='SET NULL',
    )


def downgrade() -> None:
    op.drop_constraint('fk_chat_events_token_id', 'chat_events', type_='foreignkey')
    op.drop_index(op.f('ix_chat_events_token_id'), table_name='chat_events')
    op.drop_index(op.f('ix_chat_events_source'), table_name='chat_events')
    op.drop_column('chat_events', 'token_id')
    op.drop_column('chat_events', 'source')

    op.drop_index(op.f('ix_agent_public_tokens_token_fast_hash'), table_name='agent_public_tokens')
    op.drop_index(op.f('ix_agent_public_tokens_organization_id'), table_name='agent_public_tokens')
    op.drop_index(op.f('ix_agent_public_tokens_agent_id'), table_name='agent_public_tokens')
    op.drop_table('agent_public_tokens')
