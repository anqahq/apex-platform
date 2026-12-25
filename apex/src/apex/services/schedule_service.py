"""Agent schedule service."""

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from croniter import croniter

from apex.api.v1.schemas.schedules import ScheduleCreate, ScheduleUpdate
from apex.core.exceptions import ValidationError
from apex.models.schedule import AgentSchedule
from apex.repositories.schedule_repository import ScheduleRepository

logger = logging.getLogger(__name__)


def _next_run(cron_expr: str, after: datetime) -> datetime:
    return croniter(cron_expr, after).get_next(datetime).replace(tzinfo=timezone.utc)


def _validate_cron(cron_expr: str) -> None:
    if not croniter.is_valid(cron_expr):
        raise ValidationError(f"Invalid cron expression: {cron_expr!r}")


@dataclass(frozen=True)
class ScheduledRun:
    schedule_id: UUID
    agent_id: UUID
    organization_id: UUID
    message: str


class ScheduleService:

    def __init__(self, repo: ScheduleRepository) -> None:
        self.repo = repo

    async def create(
        self, agent_id: UUID, organization_id: UUID, data: ScheduleCreate
    ) -> AgentSchedule:
        _validate_cron(data.cron_expression)
        now = datetime.now(timezone.utc)
        return await self.repo.create(
            agent_id=agent_id,
            organization_id=organization_id,
            name=data.name,
            cron_expression=data.cron_expression,
            trigger_payload=data.trigger_payload,
            enabled=data.enabled,
            next_run_at=_next_run(data.cron_expression, now) if data.enabled else None,
        )

    async def get(self, id: UUID, organization_id: UUID) -> AgentSchedule:
        schedule = await self.repo.get_by_id_and_org(id, organization_id)
        if not schedule:
            raise LookupError(f"Schedule {id} not found")
        return schedule

    async def list_for_agent(
        self, agent_id: UUID, organization_id: UUID
    ) -> list[AgentSchedule]:
        return await self.repo.get_by_agent(agent_id, organization_id)

    async def update(
        self, id: UUID, organization_id: UUID, data: ScheduleUpdate
    ) -> AgentSchedule:
        schedule = await self.get(id, organization_id)

        kwargs: dict = {}
        if data.name is not None:
            kwargs["name"] = data.name
        if data.trigger_payload is not None:
            kwargs["trigger_payload"] = data.trigger_payload

        cron_changed = data.cron_expression is not None
        enabled_changed = data.enabled is not None

        if data.cron_expression is not None:
            _validate_cron(data.cron_expression)
            kwargs["cron_expression"] = data.cron_expression
        if enabled_changed:
            kwargs["enabled"] = data.enabled

        # Recompute next_run_at when cron or enabled state changes
        if cron_changed or enabled_changed:
            effective_cron = data.cron_expression or schedule.cron_expression
            will_be_enabled = data.enabled if enabled_changed else schedule.enabled
            kwargs["next_run_at"] = (
                _next_run(effective_cron, datetime.now(timezone.utc))
                if will_be_enabled
                else None
            )

        updated = await self.repo.update(schedule.id, **kwargs)
        if updated is None:
            raise LookupError(f"Schedule {id} not found")
        return updated

    async def delete(self, id: UUID, organization_id: UUID) -> None:
        schedule = await self.get(id, organization_id)
        await self.repo.delete(schedule.id)

    async def stamp(self, schedule: AgentSchedule) -> ScheduledRun:
        """Move next_run_at forward (the caller commits) and return what the run needs."""
        now = datetime.now(timezone.utc)
        run = ScheduledRun(
            schedule_id=schedule.id,
            agent_id=schedule.agent_id,
            organization_id=schedule.organization_id,
            message=(schedule.trigger_payload or {}).get("message", ""),
        )
        await self.repo.update(
            schedule.id, last_run_at=now, next_run_at=_next_run(schedule.cron_expression, now)
        )
        return run

    async def fire(self, schedule: AgentSchedule, chat_service) -> None:
        """Stamp next_run_at, then invoke the agent (single-transaction convenience)."""
        await self.execute(await self.stamp(schedule), chat_service)

    async def execute(self, run: ScheduledRun, chat_service) -> None:
        if not run.message:
            logger.warning(
                "Schedule %s has no message in trigger_payload — skipping", run.schedule_id
            )
            return

        result = await chat_service.chat(
            agent_id=run.agent_id,
            user_message=run.message,
            organization_id=run.organization_id,
            principal=f"schedule:{run.schedule_id}",  # synthetic — no real user session
        )
        logger.info(
            "Schedule %s fired successfully (agent=%s), response: %s",
            run.schedule_id,
            run.agent_id,
            str(result.get("content", ""))[:120],
        )
