"""AuditLog repository — insert-only plus filtered query for the viewer."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apex.models.audit_log import AuditLog


class AuditLogRepository:

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(self, **fields) -> AuditLog:
        row = AuditLog(**fields)
        self.session.add(row)
        await self.session.flush()
        await self.session.refresh(row)
        return row

    async def query(
        self,
        org_id: UUID,
        *,
        user_id: UUID | None = None,
        action: str | None = None,
        resource_type: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[AuditLog], int]:
        base = select(AuditLog).where(AuditLog.organization_id == org_id)
        if user_id is not None:
            base = base.where(AuditLog.user_id == user_id)
        if action is not None:
            base = base.where(AuditLog.action == action)
        if resource_type is not None:
            base = base.where(AuditLog.resource_type == resource_type)
        if start is not None:
            base = base.where(AuditLog.created_at >= start)
        if end is not None:
            base = base.where(AuditLog.created_at <= end)

        count_result = await self.session.execute(
            select(func.count()).select_from(base.subquery())
        )
        total = count_result.scalar_one()

        rows_result = await self.session.execute(
            base.order_by(AuditLog.created_at.desc()).limit(limit).offset(offset)
        )
        return list(rows_result.scalars().all()), total

    async def delete_older_than(self, org_id: UUID, cutoff: datetime) -> int:
        from sqlalchemy import delete

        result = await self.session.execute(
            delete(AuditLog).where(
                AuditLog.organization_id == org_id,
                AuditLog.created_at < cutoff,
            )
        )
        return result.rowcount  # type: ignore[attr-defined]
