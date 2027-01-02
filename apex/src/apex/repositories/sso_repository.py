"""Repository for SsoConfig CRUD operations."""

from typing import Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apex.models.sso import SsoConfig
from apex.models.user import Organization
from apex.repositories.base import BaseRepository


class SsoConfigRepository(BaseRepository[SsoConfig]):

    def __init__(self, session: AsyncSession):
        super().__init__(SsoConfig, session)

    async def get_by_org(self, org_id: UUID) -> Optional[SsoConfig]:
        result = await self.session.execute(
            select(SsoConfig).where(SsoConfig.organization_id == org_id)
        )
        return result.scalar_one_or_none()

    async def any_for_orgs(self, org_ids: set[UUID]) -> bool:
        """True if any of the orgs has an SSO config (enabled or not)."""
        if not org_ids:
            return False
        result = await self.session.execute(
            select(SsoConfig.id).where(SsoConfig.organization_id.in_(org_ids)).limit(1)
        )
        return result.first() is not None

    async def get_forced(self, org_id: UUID) -> Optional[SsoConfig]:
        """Enabled config that forces SSO for the org, if any."""
        result = await self.session.execute(
            select(SsoConfig).where(
                SsoConfig.organization_id == org_id,
                SsoConfig.force_sso.is_(True),
                SsoConfig.enabled.is_(True),
            )
        )
        return result.scalar_one_or_none()

    async def forced_org_ids(self, org_ids: set[UUID]) -> set[UUID]:
        """Subset of org_ids whose enabled SSO config forces SSO."""
        if not org_ids:
            return set()
        result = await self.session.execute(
            select(SsoConfig.organization_id).where(
                SsoConfig.organization_id.in_(org_ids),
                SsoConfig.force_sso.is_(True),
                SsoConfig.enabled.is_(True),
            )
        )
        return set(result.scalars().all())

    async def get_by_org_slug(self, slug: str) -> Optional[SsoConfig]:
        """Join on organizations.slug — hit on every SAML login/ACS request."""
        result = await self.session.execute(
            select(SsoConfig)
            .join(Organization, Organization.id == SsoConfig.organization_id)
            .where(Organization.slug == slug)
        )
        return result.scalar_one_or_none()

    async def upsert(self, org_id: UUID, **fields) -> SsoConfig:
        existing = await self.get_by_org(org_id)
        if existing:
            for key, value in fields.items():
                setattr(existing, key, value)
            await self.session.flush()
            await self.session.refresh(existing)
            return existing
        return await self.create(organization_id=org_id, **fields)
