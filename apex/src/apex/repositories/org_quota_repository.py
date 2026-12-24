"""Repository for OrgQuota."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apex.models.org_quota import OrgQuota
from apex.repositories.base import BaseRepository


class OrgQuotaRepository(BaseRepository[OrgQuota]):

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(OrgQuota, session)

    async def get_by_org(self, org_id: UUID) -> OrgQuota | None:
        result = await self.session.execute(
            select(OrgQuota).where(OrgQuota.organization_id == org_id)
        )
        return result.scalar_one_or_none()

    async def upsert(
        self,
        org_id: UUID,
        monthly_token_limit: int | None,
        monthly_request_limit: int | None,
        alert_threshold_pct: int = 80,
    ) -> OrgQuota:
        existing = await self.get_by_org(org_id)
        if existing:
            updated = await self.update(
                existing.id,
                monthly_token_limit=monthly_token_limit,
                monthly_request_limit=monthly_request_limit,
                alert_threshold_pct=alert_threshold_pct,
            )
            if updated is not None:
                return updated
        return await self.create(
            organization_id=org_id,
            monthly_token_limit=monthly_token_limit,
            monthly_request_limit=monthly_request_limit,
            alert_threshold_pct=alert_threshold_pct,
        )
