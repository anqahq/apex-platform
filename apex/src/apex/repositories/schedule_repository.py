"""Agent schedule repository."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apex.models.schedule import AgentSchedule
from apex.repositories.base import BaseRepository


class ScheduleRepository(BaseRepository[AgentSchedule]):

    def __init__(self, session: AsyncSession):
        super().__init__(AgentSchedule, session)

    async def get_by_agent(
        self, agent_id: UUID, organization_id: UUID
    ) -> list[AgentSchedule]:
        result = await self.session.execute(
            select(AgentSchedule)
            .where(
                AgentSchedule.agent_id == agent_id,
                AgentSchedule.organization_id == organization_id,
            )
            .order_by(AgentSchedule.created_at)
        )
        return list(result.scalars().all())

    async def get_by_id_and_org(
        self, id: UUID, organization_id: UUID
    ) -> AgentSchedule | None:
        result = await self.session.execute(
            select(AgentSchedule).where(
                AgentSchedule.id == id,
                AgentSchedule.organization_id == organization_id,
            )
        )
        return result.scalar_one_or_none()

    async def get_due(self, now: datetime) -> list[AgentSchedule]:
        result = await self.session.execute(
            select(AgentSchedule)
            .where(
                AgentSchedule.enabled.is_(True),
                AgentSchedule.next_run_at <= now,
            )
            .order_by(AgentSchedule.next_run_at)
        )
        return list(result.scalars().all())

    async def claim_due(self, id: UUID, now: datetime) -> AgentSchedule | None:
        """Lock one schedule (FOR UPDATE SKIP LOCKED) if it is still enabled and due."""
        result = await self.session.execute(
            select(AgentSchedule)
            .where(
                AgentSchedule.id == id,
                AgentSchedule.enabled.is_(True),
                AgentSchedule.next_run_at <= now,
            )
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()
