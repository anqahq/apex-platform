"""Repository for AgentVersion — immutable per-agent config snapshots."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apex.models.agent import Agent
from apex.models.agent_version import AgentVersion
from apex.repositories.base import BaseRepository


class AgentVersionRepository(BaseRepository[AgentVersion]):

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(AgentVersion, session)

    async def next_version_number(self, agent_id: UUID) -> int:
        await self.session.execute(select(Agent.id).where(Agent.id == agent_id).with_for_update())
        result = await self.session.execute(
            select(func.coalesce(func.max(AgentVersion.version_number), 0))
            .where(AgentVersion.agent_id == agent_id)
        )
        return result.scalar_one() + 1

    async def create_version(
        self,
        *,
        agent_id: UUID,
        version_number: int,
        config: dict,
        created_by_user_id: UUID | None,
        note: str | None = None,
    ) -> AgentVersion:
        return await self.create(
            agent_id=agent_id,
            version_number=version_number,
            config=config,
            created_by_user_id=created_by_user_id,
            note=note,
        )

    async def list_for_agent(self, agent_id: UUID) -> list[AgentVersion]:
        result = await self.session.execute(
            select(AgentVersion)
            .where(AgentVersion.agent_id == agent_id)
            .order_by(AgentVersion.version_number.desc())
        )
        return list(result.scalars().all())

    async def get_version(self, agent_id: UUID, version_number: int) -> AgentVersion | None:
        result = await self.session.execute(
            select(AgentVersion).where(
                AgentVersion.agent_id == agent_id,
                AgentVersion.version_number == version_number,
            )
        )
        return result.scalar_one_or_none()
