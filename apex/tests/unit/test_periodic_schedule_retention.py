import inspect
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from apex.jobs import handlers, worker
from apex.jobs.context import JobContext
from apex.jobs.enqueue import RETENTION_PURGE, SCHEDULE_TICK
from apex.services.chat_service import ChatService
from apex.services.schedule_service import ScheduleService

NOW = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)


def _periodic(job_type):
    return next(p for p in worker.PERIODIC_JOBS if p.job_type == job_type)


def test_schedule_tick_every_30s_and_retention_daily():
    assert _periodic(SCHEDULE_TICK).interval == timedelta(seconds=30)
    assert _periodic(RETENTION_PURGE).interval == timedelta(days=1)


def test_retention_dedupe_key_is_per_utc_day():
    p = _periodic(RETENTION_PURGE)
    assert p.key(NOW) == p.key(NOW + timedelta(hours=5))
    assert p.key(NOW) != p.key(NOW + timedelta(days=1))
    assert _periodic(SCHEDULE_TICK).key(NOW) == f"periodic:{SCHEDULE_TICK}"


@pytest.mark.asyncio
async def test_enqueue_periodic_enqueues_both_jobs():
    repo = MagicMock()
    repo.last_created_at = AsyncMock(return_value=None)
    repo.enqueue = AsyncMock()
    with patch.object(worker, "JobRepository", return_value=repo):
        due = await worker.enqueue_periodic(MagicMock(), worker.PERIODIC_JOBS, NOW)
    assert SCHEDULE_TICK in due and RETENTION_PURGE in due
    keys = {c.args[0]: c.kwargs["dedupe_key"] for c in repo.enqueue.await_args_list}
    assert keys[RETENTION_PURGE] == "periodic:retention_purge:2026-01-01"
    assert keys[SCHEDULE_TICK] == "periodic:schedule_tick"


@pytest.mark.asyncio
async def test_enqueue_periodic_skips_recent_jobs():
    repo = MagicMock()
    repo.last_created_at = AsyncMock(return_value=NOW - timedelta(seconds=5))
    repo.enqueue = AsyncMock()
    with patch.object(worker, "JobRepository", return_value=repo):
        due = await worker.enqueue_periodic(MagicMock(), worker.PERIODIC_JOBS, NOW)
    assert due == []


class FakeChat:
    """Same signature as ``ChatService.chat``: a stray kwarg raises TypeError."""

    async def chat(
        self, agent_id, user_message, organization_id, principal,
        conversation_id=None, attachments=None, source="portal", token_id=None,
    ):
        self.principal = principal
        return {"content": "ok"}


def test_fake_chat_signature_matches_real():
    assert inspect.signature(FakeChat.chat).parameters.keys() == inspect.signature(ChatService.chat).parameters.keys()


@pytest.mark.asyncio
async def test_fire_passes_synthetic_principal():
    repo = MagicMock()
    repo.update = AsyncMock()
    schedule = SimpleNamespace(
        id=uuid4(), agent_id=uuid4(), organization_id=uuid4(),
        cron_expression="* * * * *", trigger_payload={"message": "hi"},
    )
    chat = FakeChat()
    await ScheduleService(repo).fire(schedule, chat)
    assert chat.principal == f"schedule:{schedule.id}"


def _factory(session):
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=session)
    cm.__aexit__ = AsyncMock(return_value=False)
    return MagicMock(return_value=cm)


@pytest.mark.asyncio
async def test_schedule_tick_fires_all_due_despite_failure():
    session = MagicMock()
    session.commit = AsyncMock()
    due = [SimpleNamespace(id=uuid4()), SimpleNamespace(id=uuid4())]
    repo = MagicMock()
    repo.get_due = AsyncMock(return_value=due)
    svc = MagicMock()
    svc.fire = AsyncMock(side_effect=[RuntimeError("boom"), None])
    build = MagicMock(return_value="chat")
    ctx = JobContext(_factory(session), None, 1, MagicMock(), AsyncMock())
    with patch.object(handlers, "ScheduleRepository", return_value=repo), \
            patch.object(handlers, "ScheduleService", return_value=svc):
        await handlers.make_schedule_tick_handler(build)({}, ctx)
    assert svc.fire.await_count == 2
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_retention_handler_runs_once():
    session = MagicMock()
    redis = object()
    ctx = JobContext(_factory(session), None, 1, MagicMock(), AsyncMock())
    with patch.object(handlers.retention_worker, "run_once", AsyncMock()) as run_once:
        await handlers.make_retention_handler(redis)({}, ctx)
    run_once.assert_awaited_once_with(session, redis)


def test_default_handlers_cover_periodic_table():
    worker.validate_periodic(worker.PERIODIC_JOBS, handlers.build_default_handlers(MagicMock()))
