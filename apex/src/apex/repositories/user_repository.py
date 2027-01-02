"""Repositories for users and organization memberships."""

from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from apex.models.user import Organization, OrganizationMember, User

MembershipRow = tuple[OrganizationMember, Organization]


class UserRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get(self, user_id: UUID) -> User | None:
        result = await self.session.execute(select(User).where(User.id == user_id))
        return result.scalar_one_or_none()

    async def get_by_email(self, email: str) -> User | None:
        result = await self.session.execute(select(User).where(User.email == email))
        return result.scalar_one_or_none()

    async def find_by_email_ci(self, email: str) -> list[User]:
        """Every user whose email matches ignoring case (EmailStr only lowercases the domain)."""
        result = await self.session.execute(select(User).where(func.lower(User.email) == func.lower(email)))
        return list(result.scalars().all())

    async def lock_signup(self) -> None:
        """Serialise first-user checks: transaction-scoped advisory lock, released on commit/rollback."""
        await self.session.execute(text("SELECT pg_advisory_xact_lock(hashtext('apex_signup'))"))

    async def any_exists(self) -> bool:
        result = await self.session.execute(select(User.id).limit(1))
        return result.first() is not None

    async def add(self, user: User) -> User:
        self.session.add(user)
        await self.session.flush()
        return user


class MembershipRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add_organization(self, organization: Organization) -> Organization:
        self.session.add(organization)
        await self.session.flush()
        return organization

    async def any_organization_exists(self) -> bool:
        result = await self.session.execute(select(Organization.id).limit(1))
        return result.first() is not None

    async def add(self, member: OrganizationMember) -> OrganizationMember:
        self.session.add(member)
        await self.session.flush()
        return member

    async def list_active(self, user_id: UUID) -> list[MembershipRow]:
        result = await self.session.execute(
            select(OrganizationMember, Organization)
            .join(Organization)
            .where(OrganizationMember.user_id == user_id, OrganizationMember.is_active.is_(True))
            .order_by(OrganizationMember.created_at)
        )
        return [(m, o) for m, o in result.all()]

    async def first_active(self, user_id: UUID) -> MembershipRow | None:
        rows = await self.list_active(user_id)
        return rows[0] if rows else None

    async def get_active(self, user_id: UUID, org_id: UUID) -> MembershipRow | None:
        result = await self.session.execute(
            select(OrganizationMember, Organization)
            .join(Organization)
            .where(
                OrganizationMember.user_id == user_id,
                OrganizationMember.organization_id == org_id,
                OrganizationMember.is_active.is_(True),
            )
        )
        row = result.first()
        return (row[0], row[1]) if row else None

    async def get_any(self, user_id: UUID, org_id: UUID) -> OrganizationMember | None:
        result = await self.session.execute(
            select(OrganizationMember).where(
                OrganizationMember.user_id == user_id,
                OrganizationMember.organization_id == org_id,
            )
        )
        return result.scalar_one_or_none()

    async def org_ids_any(self, user_id: UUID) -> set[UUID]:
        """Organizations the user belongs to, active or deactivated. Unaccepted invitations do not
        count: they are not memberships."""
        result = await self.session.execute(
            select(OrganizationMember.organization_id).where(
                OrganizationMember.user_id == user_id, OrganizationMember.pending.is_(False)
            )
        )
        return set(result.scalars().all())

    async def list_pending(self, user_id: UUID) -> list[MembershipRow]:
        result = await self.session.execute(
            select(OrganizationMember, Organization)
            .join(Organization)
            .where(OrganizationMember.user_id == user_id, OrganizationMember.pending.is_(True))
            .order_by(OrganizationMember.created_at)
        )
        return [(m, o) for m, o in result.all()]

    async def get_pending(self, user_id: UUID, org_id: UUID) -> MembershipRow | None:
        return next(((m, o) for m, o in await self.list_pending(user_id) if o.id == org_id), None)

    async def get_by_invite_token(self, token: str) -> MembershipRow | None:
        result = await self.session.execute(
            select(OrganizationMember, Organization)
            .join(Organization)
            .where(OrganizationMember.invite_token == token, OrganizationMember.pending.is_(True))
        )
        row = result.first()
        return (row[0], row[1]) if row else None

    async def delete(self, member: OrganizationMember) -> None:
        await self.session.delete(member)
        await self.session.flush()

    async def get_organization(self, org_id: UUID) -> Organization | None:
        result = await self.session.execute(select(Organization).where(Organization.id == org_id))
        return result.scalar_one_or_none()
