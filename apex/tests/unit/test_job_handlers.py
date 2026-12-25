from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from apex.jobs import handlers
from apex.jobs.context import JobContext


def _factory(session):
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=session)
    cm.__aexit__ = AsyncMock(return_value=False)
    return MagicMock(return_value=cm)


def _ctx(factory, attempt=1):
    return JobContext(factory, None, attempt, MagicMock(), AsyncMock())


def _session():
    s = MagicMock()
    s.commit = AsyncMock()
    return s


@pytest.mark.parametrize(
    "attempt,status,expected",
    [(1, "running", False), (2, "running", True), (2, "pending", False), (3, "failed", False)],
)
def test_needs_reset(attempt, status, expected):
    assert handlers.needs_reset(attempt, status) is expected


async def _reset(attempt, status):
    session = _session()
    repo = MagicMock()
    repo.get = AsyncMock(return_value=SimpleNamespace(status=status))
    repo.update = AsyncMock()
    run_id = uuid4()
    with patch.object(handlers, "EvaluationRunRepository", return_value=repo):
        done = await handlers.reset_reclaimed_run(_factory(session), run_id, attempt)
    return done, repo, run_id


@pytest.mark.asyncio
async def test_reclaimed_running_run_is_reset_to_pending():
    done, repo, run_id = await _reset(2, "running")
    assert done is True
    repo.update.assert_awaited_once_with(run_id, status="pending")


@pytest.mark.asyncio
async def test_first_attempt_run_is_not_reset():
    done, repo, _ = await _reset(1, "running")
    assert done is False
    repo.update.assert_not_awaited()


@pytest.mark.asyncio
async def test_evaluation_handler_resets_then_processes():
    run_id = uuid4()
    calls = []
    ctx = _ctx(MagicMock(), attempt=2)
    process = AsyncMock(side_effect=lambda *a, **k: calls.append("process"))
    reset = AsyncMock(side_effect=lambda *a, **k: calls.append("reset") or True)
    with patch.object(handlers, "reset_reclaimed_run", reset), patch(
        "apex.worker.process_evaluation_job", process
    ):
        await handlers.make_evaluation_handler()({"run_id": str(run_id)}, ctx)
    assert calls == ["reset", "process"]
    reset.assert_awaited_once_with(ctx.session_factory, run_id, 2)
    process.assert_awaited_once_with(
        run_id, ctx.session_factory, runtime_factory=ctx.runtime_factory
    )


@pytest.mark.asyncio
async def test_webhook_delivery_handler_delivers_and_commits():
    session = _session()
    delivery_id = uuid4()
    svc = MagicMock()
    svc.deliver = AsyncMock()
    with patch.object(handlers, "_webhook_service", return_value=svc):
        await handlers.webhook_delivery_handler(
            {"delivery_id": str(delivery_id)}, _ctx(_factory(session))
        )
    svc.deliver.assert_awaited_once_with(delivery_id)
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_retry_sweep_delivers_each_due_delivery():
    session = _session()
    due = [SimpleNamespace(id=uuid4()), SimpleNamespace(id=uuid4())]
    svc = MagicMock()
    svc.delivery_repo.get_due_retries = AsyncMock(return_value=due)
    svc.deliver = AsyncMock()
    with patch.object(handlers, "_webhook_service", return_value=svc):
        await handlers.webhook_retry_sweep_handler({}, _ctx(_factory(session)))
    assert [c.args[0] for c in svc.deliver.await_args_list] == [d.id for d in due]
    session.commit.assert_awaited_once()


def test_default_registry_and_periodic_sweep_interval():
    from apex.jobs.registry import validate_periodic
    from apex.jobs.worker import PERIODIC_JOBS
    from apex.services.webhook_service import _RETRY_BACKOFF

    registry = handlers.build_default_handlers(object())
    assert set(registry) == {
        "evaluation_run", "webhook_delivery", "webhook_retry_sweep", "schedule_tick", "retention_purge",
        "conversation_state_cleanup",
    }
    validate_periodic(PERIODIC_JOBS, registry)
    sweep = next(p for p in PERIODIC_JOBS if p.job_type == "webhook_retry_sweep")
    assert sweep.interval.total_seconds() <= min(_RETRY_BACKOFF)


@pytest.mark.asyncio
async def test_webhook_service_uses_injected_enqueue():
    from apex.services.webhook_service import WebhookService

    webhook = SimpleNamespace(id=uuid4())
    delivery = SimpleNamespace(id=uuid4())
    webhook_repo, delivery_repo = AsyncMock(), AsyncMock()
    webhook_repo.list_enabled_for_event.return_value = [webhook]
    delivery_repo.create_delivery.return_value = delivery
    enqueue = AsyncMock()
    svc = WebhookService(webhook_repo, delivery_repo, enqueue=enqueue)
    await svc.fire_event(uuid4(), "agent.updated", {})
    enqueue.assert_awaited_once_with(delivery.id)
    delivery_repo.get.assert_not_awaited()


@pytest.mark.asyncio
async def test_scheduled_webhook_is_awaited_before_commit():
    """fire_event runs inside the tick transaction: enqueued before commit, no detached task."""
    import asyncio

    from apex.services.chat_service import ChatService

    order: list[str] = []
    session = _session()
    session.commit = AsyncMock(side_effect=lambda: order.append("commit"))

    async def fire_event(**kw):
        await asyncio.sleep(0)
        order.append("fire_event")

    chat = ChatService.__new__(ChatService)
    chat.webhook_service = SimpleNamespace(fire_event=fire_event)

    class Svc:
        def __init__(self, repo): ...

        async def fire(self, schedule, chat_service):
            await chat_service.webhook_service.fire_event(org_id=uuid4(), event="conversation.ended", data={})

    repo = MagicMock()
    repo.get_due = AsyncMock(return_value=[SimpleNamespace(id=uuid4()), SimpleNamespace(id=uuid4())])
    before = asyncio.all_tasks()
    with patch.object(handlers, "ScheduleRepository", return_value=repo), patch.object(handlers, "ScheduleService", Svc):
        await handlers.make_schedule_tick_handler(lambda s, c: chat)({}, _ctx(_factory(session)))
    assert order == ["fire_event", "fire_event", "commit"]
    assert asyncio.all_tasks() == before


@pytest.mark.parametrize(
    "module",
    ["apex.services.chat_service", "apex.services.evaluation_service",
     "apex.services.monitoring_service", "apex.api.v1.routes.agents"],
)
def test_webhook_events_are_not_fired_from_detached_tasks(module):
    import importlib
    import inspect

    assert "create_task" not in inspect.getsource(importlib.import_module(module))
