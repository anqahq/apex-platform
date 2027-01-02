"""Evaluation run and score repositories."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from uuid import UUID

from sqlalchemy import cast, delete, select, update
from sqlalchemy.dialects.postgresql import DATE
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from apex.models.evaluation import (
    EvaluationCheck,
    EvaluationJudgeConfig,
    EvaluationRun,
    EvaluationScore,
    SavedConversation,
    TestSuite,
)
from apex.repositories.base import BaseRepository


class SavedConversationRepository(BaseRepository[SavedConversation]):
    """Repository for saved conversations (evaluation bookmarks)."""

    def __init__(self, session: AsyncSession):
        super().__init__(SavedConversation, session)

    async def get_by_id_and_organization(
        self,
        id: UUID,
        organization_id: UUID,
    ) -> Optional[SavedConversation]:
        """Get a saved conversation by ID and organization."""
        result = await self.session.execute(
            select(SavedConversation).where(
                SavedConversation.id == id,
                SavedConversation.organization_id == organization_id,
            )
        )
        return result.scalar_one_or_none()

    async def get_many_for_org(
        self, ids: list[UUID], organization_id: UUID
    ) -> list[SavedConversation]:
        """The org's saved conversations with these ids, in the order of ``ids``."""
        if not ids:
            return []
        result = await self.session.execute(
            select(SavedConversation).where(
                SavedConversation.id.in_(ids),
                SavedConversation.organization_id == organization_id,
            )
        )
        by_id = {s.id: s for s in result.scalars().all()}
        return [by_id[i] for i in ids if i in by_id]

    async def list_by_organization(
        self,
        organization_id: UUID,
        skip: int = 0,
        limit: int = 100,
    ) -> list[SavedConversation]:
        """List saved conversations for an organization (newest first)."""
        result = await self.session.execute(
            select(SavedConversation)
            .where(SavedConversation.organization_id == organization_id)
            .order_by(SavedConversation.created_at.desc())
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def count_by_organization(self, organization_id: UUID) -> int:
        """Count saved conversations for an organization."""
        from sqlalchemy import func

        result = await self.session.execute(
            select(func.count()).select_from(SavedConversation).where(
                SavedConversation.organization_id == organization_id
            )
        )
        return result.scalar() or 0

    async def delete_older_than(self, org_id: UUID, cutoff: datetime, batch: int = 1000) -> int:
        total = 0
        while True:
            subq = (
                select(SavedConversation.id)
                .where(
                    SavedConversation.organization_id == org_id,
                    SavedConversation.created_at < cutoff,
                )
                .limit(batch)
            )
            result = await self.session.execute(
                delete(SavedConversation).where(SavedConversation.id.in_(subq))
            )
            total += result.rowcount  # type: ignore[attr-defined]
            if result.rowcount == 0:  # type: ignore[attr-defined]
                break
        return total

    async def get_by_conversation_id_and_organization(
        self,
        conversation_id: UUID,
        organization_id: UUID,
    ) -> Optional[SavedConversation]:
        """Get the most recent saved conversation matching a conversation_id and organization."""
        result = await self.session.execute(
            select(SavedConversation)
            .where(
                SavedConversation.conversation_id == conversation_id,
                SavedConversation.organization_id == organization_id,
            )
            .order_by(SavedConversation.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()


class EvaluationJudgeConfigRepository(BaseRepository[EvaluationJudgeConfig]):
    """Repository for evaluation judge configs."""

    def __init__(self, session: AsyncSession):
        super().__init__(EvaluationJudgeConfig, session)

    async def get_by_id_and_organization(
        self,
        id: UUID,
        organization_id: UUID,
    ) -> Optional[EvaluationJudgeConfig]:
        """Get a judge config by ID and organization."""
        result = await self.session.execute(
            select(EvaluationJudgeConfig).where(
                EvaluationJudgeConfig.id == id,
                EvaluationJudgeConfig.organization_id == organization_id,
            )
        )
        return result.scalar_one_or_none()

    async def get_by_name(
        self, organization_id: UUID, name: str
    ) -> Optional[EvaluationJudgeConfig]:
        result = await self.session.execute(
            select(EvaluationJudgeConfig)
            .where(
                EvaluationJudgeConfig.organization_id == organization_id,
                EvaluationJudgeConfig.name == name,
            )
            .order_by(EvaluationJudgeConfig.created_at)
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_by_organization(
        self,
        organization_id: UUID,
        skip: int = 0,
        limit: int = 100,
    ) -> list[EvaluationJudgeConfig]:
        """List judge configs for an organization."""
        result = await self.session.execute(
            select(EvaluationJudgeConfig)
            .where(EvaluationJudgeConfig.organization_id == organization_id)
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def count_by_organization(self, organization_id: UUID) -> int:
        """Count judge configs for an organization."""
        from sqlalchemy import func

        result = await self.session.execute(
            select(func.count()).select_from(EvaluationJudgeConfig).where(
                EvaluationJudgeConfig.organization_id == organization_id
            )
        )
        return result.scalar() or 0


class EvaluationRunRepository(BaseRepository[EvaluationRun]):
    """Repository for evaluation runs."""

    def __init__(self, session: AsyncSession):
        super().__init__(EvaluationRun, session)

    async def claim_pending(self, id: UUID) -> bool:
        """Flip ``pending`` -> ``running`` atomically; False if another worker got there first.

        The UPDATE takes the row lock, so a concurrent claimer blocks until this
        transaction ends and then no longer sees ``pending``.
        """
        result = await self.session.execute(
            update(EvaluationRun)
            .where(EvaluationRun.id == id, EvaluationRun.status == "pending")
            .values(status="running")
            .execution_options(synchronize_session="fetch")
        )
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def get_with_scores(self, id: UUID) -> Optional[EvaluationRun]:
        """Get run with scores loaded."""
        result = await self.session.execute(
            select(EvaluationRun)
            .where(EvaluationRun.id == id)
            .options(selectinload(EvaluationRun.scores))
        )
        return result.scalar_one_or_none()

    def _list_query(
        self,
        organization_id: UUID,
        status: Optional[str] = None,
        created_after: Optional[datetime] = None,
        created_before: Optional[datetime] = None,
    ):
        """Base query for list/count with filters."""
        q = select(EvaluationRun).where(
            EvaluationRun.organization_id == organization_id
        )
        if status is not None:
            q = q.where(EvaluationRun.status == status)
        if created_after is not None:
            q = q.where(EvaluationRun.created_at >= created_after)
        if created_before is not None:
            q = q.where(EvaluationRun.created_at <= created_before)
        return q

    async def count_by_organization(
        self,
        organization_id: UUID,
        status: Optional[str] = None,
        created_after: Optional[datetime] = None,
        created_before: Optional[datetime] = None,
    ) -> int:
        """Count runs for an organization with optional filters."""
        from sqlalchemy import func

        q = select(func.count()).select_from(EvaluationRun).where(
            EvaluationRun.organization_id == organization_id
        )
        if status is not None:
            q = q.where(EvaluationRun.status == status)
        if created_after is not None:
            q = q.where(EvaluationRun.created_at >= created_after)
        if created_before is not None:
            q = q.where(EvaluationRun.created_at <= created_before)
        result = await self.session.execute(q)
        return result.scalar() or 0

    async def list_by_organization(
        self,
        organization_id: UUID,
        status: Optional[str] = None,
        created_after: Optional[datetime] = None,
        created_before: Optional[datetime] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> list[EvaluationRun]:
        """List runs for an organization, optionally filtered by status and time."""
        q = (
            self._list_query(
                organization_id,
                status=status,
                created_after=created_after,
                created_before=created_before,
            )
            .order_by(EvaluationRun.created_at.desc())
            .offset(skip)
            .limit(limit)
        )
        result = await self.session.execute(q)
        return list(result.scalars().all())

    async def list_by_test_suite(
        self,
        test_suite_id: UUID,
        organization_id: UUID,
        limit: int = 20,
    ) -> list[EvaluationRun]:
        """List runs linked to a test suite (newest first)."""
        result = await self.session.execute(
            select(EvaluationRun)
            .where(
                EvaluationRun.test_suite_id == test_suite_id,
                EvaluationRun.organization_id == organization_id,
            )
            .order_by(EvaluationRun.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


class EvaluationScoreRepository(BaseRepository[EvaluationScore]):
    """Repository for evaluation scores."""

    def __init__(self, session: AsyncSession):
        super().__init__(EvaluationScore, session)

    async def list_by_run_id(
        self,
        run_id: UUID,
        skip: int = 0,
        limit: int = 500,
    ) -> list[EvaluationScore]:
        """List scores for a run (paginated)."""
        result = await self.session.execute(
            select(EvaluationScore)
            .where(EvaluationScore.run_id == run_id)
            .order_by(EvaluationScore.created_at)
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def count_by_run_id(self, run_id: UUID) -> int:
        """Return the number of scores for a run."""
        from sqlalchemy import func

        result = await self.session.execute(
            select(func.count()).select_from(EvaluationScore).where(
                EvaluationScore.run_id == run_id
            )
        )
        return result.scalar() or 0

    async def get_by_id_and_run_id(
        self, score_id: UUID, run_id: UUID
    ) -> Optional[EvaluationScore]:
        """Get a score by ID and run_id (ensures score belongs to the run)."""
        result = await self.session.execute(
            select(EvaluationScore).where(
                EvaluationScore.id == score_id,
                EvaluationScore.run_id == run_id,
            )
        )
        return result.scalar_one_or_none()

    async def delete_older_than(self, org_id: UUID, cutoff: datetime, batch: int = 1000) -> int:
        total = 0
        while True:
            subq = (
                select(EvaluationScore.id)
                .join(EvaluationRun, EvaluationScore.run_id == EvaluationRun.id)
                .where(
                    EvaluationRun.organization_id == org_id,
                    EvaluationScore.created_at < cutoff,
                )
                .limit(batch)
            )
            result = await self.session.execute(
                delete(EvaluationScore).where(EvaluationScore.id.in_(subq))
            )
            total += result.rowcount  # type: ignore[attr-defined]
            if result.rowcount == 0:  # type: ignore[attr-defined]
                break
        return total

    async def get_score_trends(
        self,
        organization_id: UUID,
        days: int = 30,
    ) -> list[dict[str, Any]]:
        """Return raw (date, agent_id, agent_name, scores) rows for completed runs in the last N days."""
        from apex.models.agent import Agent

        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        result = await self.session.execute(
            select(
                cast(EvaluationRun.created_at, DATE).label("date"),
                EvaluationRun.agent_id,
                Agent.name.label("agent_name"),
                EvaluationScore.scores,
            )
            .join(EvaluationRun, EvaluationScore.run_id == EvaluationRun.id)
            .outerjoin(Agent, EvaluationRun.agent_id == Agent.id)
            .where(
                EvaluationRun.organization_id == organization_id,
                EvaluationRun.status == "completed",
                EvaluationRun.created_at >= cutoff,
            )
            .order_by(cast(EvaluationRun.created_at, DATE))
        )
        return [
            {
                "date": str(row.date),
                "agent_id": str(row.agent_id) if row.agent_id else None,
                "agent_name": row.agent_name,
                "scores": row.scores or {},
            }
            for row in result.all()
        ]

    async def set_human_review(
        self,
        score_id: UUID,
        run_id: UUID,
        human_score: float,
        human_comment: Optional[str] = None,
    ) -> Optional[EvaluationScore]:
        """Set human score and comment on a score; returns updated score or None if not found."""
        score = await self.get_by_id_and_run_id(score_id, run_id)
        if not score:
            return None
        score.human_score = human_score
        score.human_comment = human_comment
        score.human_reviewed_at = datetime.now(timezone.utc)
        await self.session.flush()
        await self.session.refresh(score)
        return score

    async def list_by_run_ids_and_saved_conv(
        self,
        run_ids: list[UUID],
        saved_conversation_ids: list[UUID],
    ) -> list[EvaluationScore]:
        """Fetch scores for specific runs + saved conversation IDs (for suite comparison)."""
        if not run_ids or not saved_conversation_ids:
            return []
        result = await self.session.execute(
            select(EvaluationScore).where(
                EvaluationScore.run_id.in_(run_ids),
                EvaluationScore.saved_conversation_id.in_(saved_conversation_ids),
            )
        )
        return list(result.scalars().all())

    async def list_for_improvement(
        self, org_id: UUID, agent_id: UUID, score_ids: list[UUID]
    ) -> list[tuple[EvaluationScore, SavedConversation]]:
        """Scores of runs of this agent in this org that have a saved conversation, in the order of ``score_ids``."""
        if not score_ids:
            return []
        result = await self.session.execute(
            select(EvaluationScore, SavedConversation)
            .join(EvaluationRun, EvaluationScore.run_id == EvaluationRun.id)
            .join(SavedConversation, EvaluationScore.saved_conversation_id == SavedConversation.id)
            .where(
                EvaluationScore.id.in_(score_ids),
                EvaluationRun.organization_id == org_id,
                EvaluationRun.agent_id == agent_id,
                SavedConversation.organization_id == org_id,
            )
        )
        by_id = {score.id: (score, conv) for score, conv in result.all()}
        return [by_id[i] for i in score_ids if i in by_id]

    async def get_low_scores_with_conversations(
        self,
        org_id: UUID,
        agent_id: Optional[UUID],
        days: int,
        threshold: float,
    ) -> list["LowScoreRow"]:
        """Return completed scored turns (with saved conversation text) where avg score < threshold."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        q = (
            select(EvaluationScore, SavedConversation)
            .join(EvaluationRun, EvaluationScore.run_id == EvaluationRun.id)
            .join(SavedConversation, EvaluationScore.saved_conversation_id == SavedConversation.id)
            .where(
                EvaluationRun.organization_id == org_id,
                EvaluationRun.status == "completed",
                EvaluationRun.created_at >= cutoff,
                EvaluationScore.saved_conversation_id.isnot(None),
            )
            .order_by(EvaluationRun.created_at.desc())
            .limit(500)
        )
        if agent_id is not None:
            q = q.where(EvaluationRun.agent_id == agent_id)

        result = await self.session.execute(q)
        rows: list[LowScoreRow] = []
        for score, conv in result.all():
            if not score.scores or not conv:
                continue
            vals = [v for v in score.scores.values() if isinstance(v, (int, float))]
            if not vals:
                continue
            avg = sum(vals) / len(vals)
            if avg >= threshold:
                continue
            rows.append(LowScoreRow(
                score_id=score.id,
                saved_conversation_id=score.saved_conversation_id,
                label=conv.label,
                avg_score=avg,
                messages=conv.messages or [],
            ))
        return rows


@dataclass
class LowScoreRow:
    score_id: UUID
    saved_conversation_id: UUID
    label: str
    avg_score: float
    messages: list[dict[str, Any]]


class TestSuiteRepository(BaseRepository[TestSuite]):
    """Repository for test suites."""

    def __init__(self, session: AsyncSession):
        super().__init__(TestSuite, session)

    async def get_by_id_and_organization(
        self, id: UUID, organization_id: UUID
    ) -> Optional[TestSuite]:
        result = await self.session.execute(
            select(TestSuite).where(
                TestSuite.id == id,
                TestSuite.organization_id == organization_id,
            )
        )
        return result.scalar_one_or_none()

    async def list_run_on_change(
        self, agent_ids: list[UUID], organization_id: UUID
    ) -> list[TestSuite]:
        """Suites of these agents that want a run when the agent or its knowledge changes."""
        if not agent_ids:
            return []
        result = await self.session.execute(
            select(TestSuite).where(
                TestSuite.organization_id == organization_id,
                TestSuite.agent_id.in_(agent_ids),
                TestSuite.run_on_change.is_(True),
            )
        )
        return list(result.scalars().all())

    async def list_for_agent(self, organization_id: UUID, agent_id: UUID) -> list[TestSuite]:
        result = await self.session.execute(
            select(TestSuite)
            .where(TestSuite.organization_id == organization_id, TestSuite.agent_id == agent_id)
            .order_by(TestSuite.created_at)
        )
        return list(result.scalars().all())

    async def list_by_organization(
        self,
        organization_id: UUID,
        skip: int = 0,
        limit: int = 100,
    ) -> list[TestSuite]:
        result = await self.session.execute(
            select(TestSuite)
            .where(TestSuite.organization_id == organization_id)
            .order_by(TestSuite.created_at.desc())
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def count_by_organization(self, organization_id: UUID) -> int:
        from sqlalchemy import func

        result = await self.session.execute(
            select(func.count()).select_from(TestSuite).where(
                TestSuite.organization_id == organization_id
            )
        )
        return result.scalar() or 0


class EvaluationCheckRepository(BaseRepository[EvaluationCheck]):
    """Repository for pass/fail checks."""

    def __init__(self, session: AsyncSession):
        super().__init__(EvaluationCheck, session)

    async def get_by_id_and_organization(
        self, id: UUID, organization_id: UUID
    ) -> Optional[EvaluationCheck]:
        result = await self.session.execute(
            select(EvaluationCheck).where(
                EvaluationCheck.id == id,
                EvaluationCheck.organization_id == organization_id,
            )
        )
        return result.scalar_one_or_none()

    async def list_open_for_run(self, run_id: UUID) -> list[EvaluationCheck]:
        """Checks not yet completed that compare this run."""
        result = await self.session.execute(
            select(EvaluationCheck).where(
                EvaluationCheck.completed_at.is_(None),
                (EvaluationCheck.target_run_id == run_id)
                | (EvaluationCheck.baseline_run_id == run_id),
            )
        )
        return list(result.scalars().all())

    async def claim_completion(self, id: UUID, passed: bool) -> bool:
        """Stamp the check completed once; False when another worker already did."""
        result = await self.session.execute(
            update(EvaluationCheck)
            .where(EvaluationCheck.id == id, EvaluationCheck.completed_at.is_(None))
            .values(passed=passed, completed_at=datetime.now(timezone.utc))
            .execution_options(synchronize_session="fetch")
        )
        return bool(result.rowcount)  # type: ignore[attr-defined]
