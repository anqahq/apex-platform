"""Repository for RetentionPolicy — per-org data-retention configuration."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apex.models.retention import RetentionPolicy
from apex.repositories.base import BaseRepository


class RetentionPolicyRepository(BaseRepository[RetentionPolicy]):

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(RetentionPolicy, session)

    async def get_by_org(self, org_id: UUID) -> RetentionPolicy | None:
        result = await self.session.execute(
            select(RetentionPolicy).where(RetentionPolicy.organization_id == org_id)
        )
        return result.scalar_one_or_none()

    async def list_enabled(self) -> list[RetentionPolicy]:
        result = await self.session.execute(
            select(RetentionPolicy).where(RetentionPolicy.enabled.is_(True))
        )
        return list(result.scalars().all())

    async def upsert(
        self,
        org_id: UUID,
        *,
        retain_conversations_days: int | None,
        retain_audit_logs_days: int | None,
        retain_eval_scores_days: int | None,
        enabled: bool,
    ) -> RetentionPolicy:
        existing = await self.get_by_org(org_id)
        if existing:
            updated = await self.update(
                existing.id,
                retain_conversations_days=retain_conversations_days,
                retain_audit_logs_days=retain_audit_logs_days,
                retain_eval_scores_days=retain_eval_scores_days,
                enabled=enabled,
            )
            if updated is not None:
                return updated
        return await self.create(
            organization_id=org_id,
            retain_conversations_days=retain_conversations_days,
            retain_audit_logs_days=retain_audit_logs_days,
            retain_eval_scores_days=retain_eval_scores_days,
            enabled=enabled,
        )
