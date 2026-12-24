"""Role service — resolves effective permissions for a user in an org."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apex.core.security import ROLE_PERMISSIONS, expand_permissions
from apex.models.user import OrganizationMember
from apex.repositories.role_repository import RoleRepository


class RoleService:

    def __init__(self, session: AsyncSession):
        self.session = session
        self.repo = RoleRepository(session)

    async def resolve_permissions(self, user_id: UUID, org_id: UUID) -> list[str]:
        """Return fully-expanded permissions for the user in this org.

        Unions all assigned Role.permissions rows. Falls back to the static
        ROLE_PERMISSIONS map when no RoleAssignment rows exist (legacy members
        who pre-date the 3.3 migration and weren't backfilled).
        """
        assignments = await self.repo.assignments_for_user(user_id, org_id)
        if not assignments:
            result = await self.session.execute(
                select(OrganizationMember).where(
                    OrganizationMember.user_id == user_id,
                    OrganizationMember.organization_id == org_id,
                    OrganizationMember.is_active.is_(True),
                )
            )
            member = result.scalar_one_or_none()
            legacy_role = member.role if member else ""
            return expand_permissions(ROLE_PERMISSIONS.get(legacy_role, []))

        perms: set[str] = set()
        for a in assignments:
            role = await self.repo.get(a.role_id)
            if role:
                perms.update(role.permissions)
        return expand_permissions(list(perms))
