"""Run on change: a saved draft or a changed knowledge base queues the agent's suite runs."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from apex.jobs.enqueue import enqueue_suite_run
from apex.repositories.evaluation_repository import TestSuiteRepository
from apex.repositories.tool_repository import ToolRepository
from apex.services.agent_overlay import TARGET_DRAFT, TARGET_LIVE


class RunOnChange:
    """Queues debounced ``suite_run`` jobs for suites with ``run_on_change``."""

    def __init__(
        self, suite_repo: TestSuiteRepository, tool_repo: ToolRepository, session: AsyncSession
    ) -> None:
        self.suite_repo = suite_repo
        self.tool_repo = tool_repo
        self.session = session

    async def draft_saved(self, agent_id: UUID, org_id: UUID) -> None:
        """A check (draft against live) per suite."""
        for suite in await self.suite_repo.list_run_on_change([agent_id], org_id):
            await enqueue_suite_run(self.session, suite.id, org_id, TARGET_DRAFT, check=True)

    async def knowledge_changed(self, knowledge_base_id: UUID, org_id: UUID) -> None:
        """A ``live`` run per suite of every agent that uses the knowledge base."""
        agent_ids = await self.tool_repo.agent_ids_using_knowledge_base(knowledge_base_id)
        for suite in await self.suite_repo.list_run_on_change(agent_ids, org_id):
            await enqueue_suite_run(self.session, suite.id, org_id, TARGET_LIVE, check=False)
