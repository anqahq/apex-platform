"""Role service — resolves effective permissions for a user in an org."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apex.core.config import settings
from apex.core.security import ROLE_PERMISSIONS, expand_permissions
from apex.models.role import Role
from apex.models.user import OrganizationMember
from apex.repositories.role_repository import RoleRepository


class RoleService:

    def __init__(self, session: AsyncSession, *, custom_roles: bool | None = None):
        self.session = session
        self.custom_roles = "custom_roles" in settings.features if custom_roles is None else custom_roles
        self.repo = RoleRepository(session)

    async def resolve_permissions(self, user_id: UUID, org_id: UUID) -> list[str]:
        """Return fully-expanded permissions for the user in this org.

        Unions all assigned Role.permissions rows. While the ``custom_roles`` switch
        is off only built-in (``is_system``) roles count; custom assignments stay in the
        database and apply again when it is on. Falls back to the static
        ROLE_PERMISSIONS map when no RoleAssignment rows exist (legacy members
        who pre-date the 3.3 migration and weren't backfilled).
        """
        roles = await self._assigned_roles(user_id, org_id)
        if not roles:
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

        return expand_permissions(sorted({p for role in roles for p in role.permissions}))

    async def _assigned_roles(self, user_id: UUID, org_id: UUID) -> list[Role]:
        assignments = await self.repo.assignments_for_user(user_id, org_id)
        found = [await self.repo.get(a.role_id) for a in assignments]
        return [r for r in found if r and (self.custom_roles or r.is_system)]
