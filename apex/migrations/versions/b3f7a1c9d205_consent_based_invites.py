"""consent-based invitations: per-membership pending state and invite token

Revision ID: b3f7a1c9d205
Revises: a9d6f2c7e541
Create Date: 2027-01-06 00:00:00.000000

organization_members gets `pending` (invited, not yet accepted) and a unique `invite_token` (the
link secret of one invitation to a not-yet-activated account). users.invite_token moves onto the
oldest membership of each not-yet-activated user, as a pending membership. Downgrade moves the
token back; accepted memberships are unaffected, pending ones without a token are dropped.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b3f7a1c9d205"
down_revision: Union[str, None] = "a9d6f2c7e541"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "organization_members",
        sa.Column("pending", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("organization_members", sa.Column("invite_token", sa.String(255), nullable=True))
    op.create_index(
        "ix_organization_members_invite_token", "organization_members", ["invite_token"], unique=True
    )
    op.execute(
        """
        UPDATE organization_members m
        SET invite_token = u.invite_token, pending = true, is_active = false
        FROM users u
        WHERE u.invite_token IS NOT NULL AND m.user_id = u.id
          AND m.id = (
            SELECT m2.id FROM organization_members m2
            WHERE m2.user_id = u.id ORDER BY m2.created_at, m2.id LIMIT 1
          )
        """
    )
    op.drop_index("ix_users_invite_token", table_name="users")
    op.drop_column("users", "invite_token")


def downgrade() -> None:
    op.add_column("users", sa.Column("invite_token", sa.String(255), nullable=True))
    op.create_index("ix_users_invite_token", "users", ["invite_token"], unique=True)
    op.execute(
        """
        UPDATE users u SET invite_token = m.invite_token
        FROM organization_members m
        WHERE m.user_id = u.id AND m.invite_token IS NOT NULL AND m.pending = true
        """
    )
    op.execute("DELETE FROM organization_members WHERE pending = true")
    op.drop_index("ix_organization_members_invite_token", table_name="organization_members")
    op.drop_column("organization_members", "invite_token")
    op.drop_column("organization_members", "pending")
