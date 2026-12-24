"""add roles and role_assignments tables (RBAC 3.3)

Revision ID: add_rbac_roles
Revises: add_audit_logs
Create Date: 2026-06-23 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "add_rbac_roles"
down_revision: Union[str, None] = "add_audit_logs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_BUILTIN_ROLES = {
    "admin": ["*"],
    "agent_builder": ["agents:*", "knowledge:*", "tools:*"],
    "analyst": ["evaluation:read", "monitoring:read", "conversations:read"],
    "end_user": ["chat:send", "chat:view_own"],
}

_LEGACY_MAP = {
    "super_admin": "admin",
    "org_admin": "admin",
    "agent_builder": "agent_builder",
    "content_manager": "agent_builder",
    "analyst": "analyst",
    "end_user": "end_user",
}


def upgrade() -> None:
    op.create_table(
        "roles",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("permissions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("is_system", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "name", name="uq_role_org_name"),
    )
    op.create_index("ix_roles_organization_id", "roles", ["organization_id"])

    op.create_table(
        "role_assignments",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("role_id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "role_id", "organization_id", name="uq_role_assignment"),
    )
    op.create_index("ix_role_assignments_organization_id", "role_assignments", ["organization_id"])
    op.create_index("ix_role_assignments_user_id", "role_assignments", ["user_id"])

    # Seed built-in roles for every existing org and backfill member assignments
    conn = op.get_bind()
    import json
    from uuid import uuid4
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)

    orgs = conn.execute(sa.text("SELECT id FROM organizations")).fetchall()
    for (org_id,) in orgs:
        role_id_map: dict[str, str] = {}
        for name, perms in _BUILTIN_ROLES.items():
            role_id = str(uuid4())
            role_id_map[name] = role_id
            conn.execute(
                sa.text(
                    "INSERT INTO roles (id, organization_id, name, permissions, is_system, created_at, updated_at) "
                    "VALUES (:id, :org_id, :name, cast(:perms as jsonb), true, :now, :now)"
                ),
                {"id": role_id, "org_id": str(org_id), "name": name, "perms": json.dumps(perms), "now": now},
            )

        members = conn.execute(
            sa.text("SELECT id, user_id, role FROM organization_members WHERE organization_id = :org_id AND is_active = true"),
            {"org_id": str(org_id)},
        ).fetchall()

        for (member_id, user_id, legacy_role) in members:
            builtin_name = _LEGACY_MAP.get(legacy_role)
            if builtin_name and builtin_name in role_id_map:
                assignment_id = str(uuid4())
                conn.execute(
                    sa.text(
                        "INSERT INTO role_assignments (id, organization_id, user_id, role_id, created_at, updated_at) "
                        "VALUES (:id, :org_id, :user_id, :role_id, :now, :now) "
                        "ON CONFLICT (user_id, role_id, organization_id) DO NOTHING"
                    ),
                    {
                        "id": assignment_id,
                        "org_id": str(org_id),
                        "user_id": str(user_id),
                        "role_id": role_id_map[builtin_name],
                        "now": now,
                    },
                )


def downgrade() -> None:
    op.drop_index("ix_role_assignments_user_id", table_name="role_assignments")
    op.drop_index("ix_role_assignments_organization_id", table_name="role_assignments")
    op.drop_table("role_assignments")
    op.drop_index("ix_roles_organization_id", table_name="roles")
    op.drop_table("roles")
