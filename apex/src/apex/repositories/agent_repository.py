"""Agent repository."""

from typing import Optional
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from apex.models.agent import Agent
from apex.models.model_ref import ModelRef
from apex.models.tool import AgentTool, Tool
from apex.repositories.base import BaseRepository


class AgentRepository(BaseRepository[Agent]):
    """Repository for agents."""

    def __init__(self, session: AsyncSession):
        """Initialize repository."""
        super().__init__(Agent, session)

    async def get_with_tools(self, id: UUID) -> Optional[Agent]:
        """Get agent with tools loaded.

        Args:
            id: Agent ID

        Returns:
            Agent with tools or None
        """
        result = await self.session.execute(
            select(Agent)
            .where(Agent.id == id)
            .options(selectinload(Agent.model_ref).selectinload(ModelRef.connection))
            .options(
                selectinload(Agent.agent_tools)
                .selectinload(AgentTool.tool)
                .selectinload(Tool.knowledge_base)
            )
        )
        return result.scalar_one_or_none()

    async def get_by_name(self, organization_id: UUID, name: str) -> Optional[Agent]:
        result = await self.session.execute(
            select(Agent)
            .where(Agent.organization_id == organization_id, Agent.name == name)
            .order_by(Agent.created_at)
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_default(self, organization_id: UUID) -> Optional[Agent]:
        """The org's default agent, else its most recently updated one."""
        result = await self.session.execute(
            select(Agent).where(Agent.organization_id == organization_id, Agent.is_default.is_(True))
        )
        agent = result.scalar_one_or_none()
        if agent:
            return agent
        result = await self.session.execute(
            select(Agent)
            .where(Agent.organization_id == organization_id)
            .order_by(Agent.updated_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def set_default(self, agent_id: UUID, organization_id: UUID) -> Optional[Agent]:
        """Make the agent the org's only default and commit; None if not in the org."""
        result = await self.session.execute(
            select(Agent).where(Agent.id == agent_id, Agent.organization_id == organization_id)
        )
        agent = result.scalar_one_or_none()
        if not agent:
            return None
        await self.session.execute(
            update(Agent)
            .where(Agent.organization_id == organization_id, Agent.id != agent_id)
            .values(is_default=False)
        )
        agent.is_default = True
        await self.session.commit()
        await self.session.refresh(agent)
        return agent

    async def get_by_organization(
        self, organization_id: UUID, skip: int = 0, limit: int = 100
    ) -> list[Agent]:
        """Get all agents for an organization.

        Args:
            organization_id: Organization ID
            skip: Number of records to skip
            limit: Maximum number of records to return

        Returns:
            List of agents
        """
        result = await self.session.execute(
            select(Agent)
            .where(Agent.organization_id == organization_id)
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())
