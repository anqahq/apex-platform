"""Repository for Role and RoleAssignment operations."""

from typing import List, Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apex.models.role import Role, RoleAssignment
from apex.repositories.base import BaseRepository


_BUILTIN_ROLES: dict[str, list[str]] = {
    "admin": ["*"],
    "agent_builder": ["agents:*", "knowledge:*", "tools:*", "connections:view"],
    "analyst": ["evaluation:read", "monitoring:read", "conversations:read", "connections:view"],
    "end_user": ["chat:send", "chat:view_own"],
}

# Maps legacy OrganizationMember.role values to seeded built-in role names
LEGACY_ROLE_MAP: dict[str, str] = {
    "super_admin": "admin",
    "org_admin": "admin",
    "agent_builder": "agent_builder",
    "content_manager": "agent_builder",
    "analyst": "analyst",
    "end_user": "end_user",
}


class RoleRepository(BaseRepository[Role]):

    def __init__(self, session: AsyncSession):
        super().__init__(Role, session)

    async def list_by_org(self, org_id: UUID) -> List[Role]:
        result = await self.session.execute(
            select(Role).where(Role.organization_id == org_id).order_by(Role.is_system.desc(), Role.name)
        )
        return list(result.scalars().all())

    async def get_by_name(self, org_id: UUID, name: str) -> Optional[Role]:
        result = await self.session.execute(
            select(Role).where(Role.organization_id == org_id, Role.name == name)
        )
        return result.scalar_one_or_none()

    async def assignments_for_user(self, user_id: UUID, org_id: UUID) -> List[RoleAssignment]:
        result = await self.session.execute(
            select(RoleAssignment).where(
                RoleAssignment.user_id == user_id,
                RoleAssignment.organization_id == org_id,
            )
        )
        return list(result.scalars().all())

    async def delete_assignments(self, user_id: UUID, org_id: UUID) -> None:
        for assignment in await self.assignments_for_user(user_id, org_id):
            await self.session.delete(assignment)
        await self.session.flush()

    async def assignment_exists(self, user_id: UUID, org_id: UUID) -> bool:
        result = await self.session.execute(
            select(RoleAssignment.id).where(
                RoleAssignment.user_id == user_id,
                RoleAssignment.organization_id == org_id,
            ).limit(1)
        )
        return result.scalar_one_or_none() is not None

    async def assign(self, user_id: UUID, role_id: UUID, org_id: UUID) -> RoleAssignment:
        existing = await self.session.execute(
            select(RoleAssignment).where(
                RoleAssignment.user_id == user_id,
                RoleAssignment.role_id == role_id,
                RoleAssignment.organization_id == org_id,
            )
        )
        row = existing.scalar_one_or_none()
        if row:
            return row
        assignment = RoleAssignment(user_id=user_id, role_id=role_id, organization_id=org_id)
        self.session.add(assignment)
        await self.session.flush()
        return assignment

    async def unassign(self, user_id: UUID, role_id: UUID, org_id: UUID) -> bool:
        result = await self.session.execute(
            select(RoleAssignment).where(
                RoleAssignment.user_id == user_id,
                RoleAssignment.role_id == role_id,
                RoleAssignment.organization_id == org_id,
            )
        )
        row = result.scalar_one_or_none()
        if not row:
            return False
        await self.session.delete(row)
        await self.session.flush()
        return True

    async def seed_builtins(self, org_id: UUID) -> None:
        """Create system roles for an org. Idempotent — safe to call on every login."""
        for name, perms in _BUILTIN_ROLES.items():
            if not await self.get_by_name(org_id, name):
                await self.create(
                    organization_id=org_id,
                    name=name,
                    permissions=perms,
                    is_system=True,
                )
