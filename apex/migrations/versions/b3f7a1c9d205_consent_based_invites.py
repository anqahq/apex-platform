"""consent-based invitations: per-membership pending state and invite token

Revision ID: b3f7a1c9d205
Revises: a9d6f2c7e541
Create Date: 2027-01-06 00:00:00.000000

organization_members gets `pending` (invited, not yet accepted) and a unique `invite_token` (the
link secret of one invitation to a not-yet-activated account).

Upgrade: for each not-yet-activated user holding a legacy users.invite_token, every active
membership becomes pending (the user never consented to any of them, and the link must not open
the others); the oldest keeps the token. users.invite_token is then dropped.
Downgrade: token-holding pending rows become active memberships again and their token goes back
to the user; every other pending row (consent invitations, extra legacy rows) is deleted.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b3f7a1c9d205"
down_revision: Union[str, None] = "a9d6f2c7e541"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UPGRADE_DATA_SQL = (
    """
    UPDATE organization_members m
    SET pending = true, is_active = false
    FROM users u
    WHERE m.user_id = u.id AND u.invite_token IS NOT NULL AND u.is_active = false
      AND m.is_active = true
    """,
    """
    UPDATE organization_members m
    SET invite_token = u.invite_token
    FROM users u
    WHERE m.user_id = u.id AND u.invite_token IS NOT NULL AND u.is_active = false
      AND m.pending = true
      AND m.id = (
        SELECT m2.id FROM organization_members m2
        WHERE m2.user_id = u.id AND m2.pending = true ORDER BY m2.created_at, m2.id LIMIT 1
      )
    """,
)

DOWNGRADE_DATA_SQL = (
    """
    UPDATE users u SET invite_token = m.invite_token
    FROM organization_members m
    WHERE m.user_id = u.id AND m.invite_token IS NOT NULL AND m.pending = true
    """,
    """
    UPDATE organization_members SET is_active = true, pending = false
    WHERE pending = true AND invite_token IS NOT NULL
    """,
    "DELETE FROM organization_members WHERE pending = true",
)


def upgrade() -> None:
    op.add_column(
        "organization_members",
        sa.Column("pending", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("organization_members", sa.Column("invite_token", sa.String(255), nullable=True))
    op.create_index(
        "ix_organization_members_invite_token", "organization_members", ["invite_token"], unique=True
    )
    for statement in UPGRADE_DATA_SQL:
        op.execute(statement)
    op.drop_index("ix_users_invite_token", table_name="users")
    op.drop_column("users", "invite_token")


def downgrade() -> None:
    op.add_column("users", sa.Column("invite_token", sa.String(255), nullable=True))
    op.create_index("ix_users_invite_token", "users", ["invite_token"], unique=True)
    for statement in DOWNGRADE_DATA_SQL:
        op.execute(statement)
    op.drop_index("ix_organization_members_invite_token", table_name="organization_members")
    op.drop_column("organization_members", "invite_token")
    op.drop_column("organization_members", "pending")
