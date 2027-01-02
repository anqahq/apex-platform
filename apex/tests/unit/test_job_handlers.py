from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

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


@pytest.mark.asyncio
async def test_evaluation_handler_processes_run():
    run_id = uuid4()
    ctx = _ctx(MagicMock(), attempt=2)
    process = AsyncMock()
    finalize = AsyncMock()
    with patch("apex.worker.process_evaluation_job", process), patch.object(
        handlers, "_finalize_checks", finalize
    ):
        await handlers.make_evaluation_handler()({"run_id": str(run_id)}, ctx)
    process.assert_awaited_once_with(
        run_id, ctx.session_factory, runtime_factory=ctx.runtime_factory, replay_builder=None
    )
    finalize.assert_awaited_once_with(run_id, ctx)


@pytest.mark.asyncio
async def test_finalize_checks_commits_and_never_raises():
    run_id = uuid4()
    session = _session()
    session.rollback = AsyncMock()
    svc = MagicMock(finalize_for_run=AsyncMock())
    with patch.object(handlers, "build_check_service", return_value=svc) as build:
        await handlers._finalize_checks(run_id, _ctx(_factory(session)))
    svc.finalize_for_run.assert_awaited_once_with(run_id)
    session.commit.assert_awaited_once()
    build.assert_called_once()

    svc.finalize_for_run = AsyncMock(side_effect=RuntimeError("boom"))
    with patch.object(handlers, "build_check_service", return_value=svc):
        await handlers._finalize_checks(run_id, _ctx(_factory(session)))
    session.rollback.assert_awaited_once()


SUITE_PAYLOAD = {
    "suite_id": str(uuid4()),
    "organization_id": str(uuid4()),
    "target": "draft",
    "check": True,
}


@pytest.mark.asyncio
async def test_suite_run_handler_starts_the_run_on_change_and_commits():
    session = _session()
    svc = MagicMock(run_on_change=AsyncMock())
    with patch.object(handlers, "build_check_service", return_value=svc):
        await handlers.make_suite_run_handler()(SUITE_PAYLOAD, _ctx(_factory(session)))
    svc.run_on_change.assert_awaited_once_with(
        UUID(SUITE_PAYLOAD["suite_id"]), UUID(SUITE_PAYLOAD["organization_id"]), "draft", True
    )
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_suite_run_handler_skips_a_vanished_suite_or_draft_but_retries_real_errors():
    from apex.core.exceptions import NotFoundError

    session = _session()
    session.rollback = AsyncMock()
    svc = MagicMock(run_on_change=AsyncMock(side_effect=NotFoundError("Draft not found")))
    with patch.object(handlers, "build_check_service", return_value=svc):
        await handlers.make_suite_run_handler()(SUITE_PAYLOAD, _ctx(_factory(session)))
    session.commit.assert_not_awaited()

    svc.run_on_change = AsyncMock(side_effect=RuntimeError("db down"))
    with patch.object(handlers, "build_check_service", return_value=svc):
        with pytest.raises(RuntimeError):
            await handlers.make_suite_run_handler()(SUITE_PAYLOAD, _ctx(_factory(session)))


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
    assert session.commit.await_count == 3  # claim, then one per delivery


def test_default_registry_and_periodic_sweep_interval():
    from apex.jobs.registry import validate_periodic
    from apex.jobs.worker import PERIODIC_JOBS
    from apex.services.webhook_service import _RETRY_BACKOFF

    registry = handlers.build_default_handlers(object())
    assert set(registry) == {
        "evaluation_run", "webhook_delivery", "webhook_retry_sweep", "schedule_tick", "retention_purge",
        "conversation_state_cleanup", "jobs_purge", "embed_documents", "suite_run",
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
    svc = WebhookService(webhook_repo, delivery_repo, enqueue=enqueue, enabled=True)
    await svc.fire_event(uuid4(), "agent.updated", {})
    enqueue.assert_awaited_once_with(delivery.id)
    delivery_repo.get.assert_not_awaited()


def _due_schedule():
    return SimpleNamespace(
        id=uuid4(), agent_id=uuid4(), organization_id=uuid4(),
        cron_expression="* * * * *", trigger_payload={"message": "go"},
    )


def _schedule_repo(schedules, events):
    repo = MagicMock()
    repo.get_due = AsyncMock(return_value=schedules)
    by_id = {s.id: s for s in schedules}
    repo.claim_due = AsyncMock(side_effect=lambda sid, now: by_id[sid])
    repo.update = AsyncMock(side_effect=lambda sid, **kw: events.append(("stamp", sid)))
    return repo


@pytest.mark.asyncio
async def test_scheduled_webhook_is_awaited_before_commit():
    """Real ScheduleService.execute -> ChatService.chat: the delivery enqueue is awaited
    inside the run's transaction (before its commit), with no detached task."""
    import asyncio
    from contextlib import asynccontextmanager

    from apex.runtime import ChatMessage, RunResult, Usage
    from apex.services.chat_service import ChatService

    events: list = []
    session = _session()
    session.commit = AsyncMock(side_effect=lambda: events.append(("commit",)))
    schedule = _due_schedule()
    agent = MagicMock()
    agent.id, agent.name, agent.organization_id = uuid4(), "A", uuid4()
    agent.system_message = agent.temperature = agent.max_tokens = None
    agent.max_iterations = 5
    agent.guardrail_config = agent.accepted_mime_types = None
    agent.agent_tools, agent.pii_config = [], {}
    conn = agent.model_ref.connection
    conn.provider = conn.connection_type = "openai"
    conn.auth_type, conn.base_url, conn.config = "none", None, {}
    agent.model_ref.runtime_id, agent.model_ref.config = "m", {}
    schedule.agent_id, schedule.organization_id = agent.id, agent.organization_id

    class Runtime:
        @asynccontextmanager
        async def client(self, spec):
            client = MagicMock()
            client.usage.return_value = Usage()
            yield client

        async def run(self, request):
            return RunResult(
                text="ok", messages=[*request.messages, ChatMessage(role="assistant", content="ok")],
                tool_calls=[], usage=Usage(), iterations=1,
            )

    async def fire_event(**kw):
        await asyncio.sleep(0)
        events.append(("enqueue", kw["event"]))

    agent_repo = AsyncMock()
    agent_repo.get_with_tools = AsyncMock(return_value=agent)
    chat = ChatService(
        agent_repo=agent_repo, tool_repo=AsyncMock(), agent_tool_repo=AsyncMock(),
        rag_tool_service=AsyncMock(), webhook_service=SimpleNamespace(fire_event=fire_event),
        runtime=Runtime(),  # type: ignore[arg-type]
    )
    repo = _schedule_repo([schedule], events)
    before = asyncio.all_tasks()
    with patch.object(handlers, "ScheduleRepository", return_value=repo):
        await handlers.make_schedule_tick_handler(lambda s, c: chat)({}, _ctx(_factory(session)))
    assert events == [("stamp", schedule.id), ("commit",), ("enqueue", "conversation.ended"), ("commit",)]
    assert asyncio.all_tasks() == before


@pytest.mark.asyncio
async def test_failing_schedule_does_not_stop_others_and_stamp_is_committed_first():
    events: list = []
    session = _session()
    session.commit = AsyncMock(side_effect=lambda: events.append(("commit",)))
    session.rollback = AsyncMock(side_effect=lambda: events.append(("rollback",)))
    bad, good = _due_schedule(), _due_schedule()
    repo = _schedule_repo([bad, good], events)

    async def chat(**kw):
        events.append(("chat", kw["principal"]))
        if kw["principal"] == f"schedule:{bad.id}":
            raise ValueError("agent exploded")
        return {"content": "ok"}

    chat_service = SimpleNamespace(chat=chat)
    with patch.object(handlers, "ScheduleRepository", return_value=repo):
        await handlers.make_schedule_tick_handler(lambda s, c: chat_service)({}, _ctx(_factory(session)))

    chats = [e for e in events if e[0] == "chat"]
    assert chats == [("chat", f"schedule:{bad.id}"), ("chat", f"schedule:{good.id}")]
    for sid in (bad.id, good.id):
        stamp = events.index(("stamp", sid))
        chat_at = events.index(("chat", f"schedule:{sid}"))
        assert ("commit",) in events[stamp:chat_at], "stamp must be committed before the agent runs"


@pytest.mark.parametrize(
    "module",
    ["apex.services.chat_service", "apex.services.evaluation_service",
     "apex.services.monitoring_service", "apex.api.v1.routes.agents"],
)
def test_webhook_events_are_not_fired_from_detached_tasks(module):
    import importlib
    import inspect

    assert "create_task" not in inspect.getsource(importlib.import_module(module))


def test_jobs_purge_is_periodic_daily():
    from apex.jobs.worker import PERIODIC_JOBS

    assert next(p for p in PERIODIC_JOBS if p.job_type == "jobs_purge").interval.days == 1


@pytest.mark.asyncio
async def test_jobs_purge_handler_deletes_with_retention_cutoff():
    session = _session()
    repo = MagicMock()
    repo.delete_finished_before = AsyncMock(return_value=3)
    ctx = JobContext(_factory(session), SimpleNamespace(jobs_retention_days=14), 1, MagicMock(), AsyncMock())
    with patch.object(handlers, "JobRepository", return_value=repo):
        await handlers.make_jobs_purge_handler()({}, ctx)
    cutoff = repo.delete_finished_before.await_args.args[0]
    from datetime import datetime, timedelta, timezone

    assert abs((datetime.now(timezone.utc) - timedelta(days=14)) - cutoff) < timedelta(seconds=5)
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_embed_documents_handler_finalizes_and_commits():
    kb_id, doc_ids = uuid4(), [uuid4(), uuid4()]
    session = _session()
    service = MagicMock()
    service.finalize_embeddings_for_documents = AsyncMock()
    handler = handlers.make_embed_documents_handler(lambda s: service)
    payload = {"knowledge_base_id": str(kb_id), "document_ids": [str(i) for i in doc_ids]}
    await handler(payload, _ctx(_factory(session)))
    service.finalize_embeddings_for_documents.assert_awaited_once_with(
        kb_id, doc_ids, final_attempt=False
    )
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_embed_documents_handler_rolls_back_and_raises_on_error():
    session = _session()
    session.rollback = AsyncMock()
    service = MagicMock()
    service.finalize_embeddings_for_documents = AsyncMock(side_effect=RuntimeError("boom"))
    handler = handlers.make_embed_documents_handler(lambda s: service)
    payload = {"knowledge_base_id": str(uuid4()), "document_ids": [str(uuid4())]}
    with pytest.raises(RuntimeError):
        await handler(payload, _ctx(_factory(session)))
    session.rollback.assert_awaited_once()
    session.commit.assert_not_awaited()


def _embed_payload():
    return {"knowledge_base_id": str(uuid4()), "document_ids": [str(uuid4())]}


@pytest.mark.asyncio
async def test_embed_handler_setup_error_on_last_attempt_marks_documents_failed():
    from apex.jobs.enqueue import EMBED_DOCUMENTS_MAX_ATTEMPTS

    session = _session()
    session.rollback = AsyncMock()
    payload = _embed_payload()
    doc = SimpleNamespace(
        id=UUID(payload["document_ids"][0]),
        knowledge_base_id=UUID(payload["knowledge_base_id"]),
        status="processing",
    )
    repo = MagicMock()
    repo.get_by_ids = AsyncMock(return_value=[doc])
    repo.update = AsyncMock()

    def build(_session):
        raise RuntimeError("cannot build embedding service at http://internal:8080")

    handler = handlers.make_embed_documents_handler(build)
    ctx = _ctx(_factory(session), attempt=EMBED_DOCUMENTS_MAX_ATTEMPTS)
    with patch.object(handlers, "DocumentRepository", return_value=repo):
        with pytest.raises(RuntimeError):
            await handler(payload, ctx)
    kwargs = repo.update.await_args.kwargs
    assert kwargs["status"] == "failed"
    assert "internal" not in kwargs["status_message"]


@pytest.mark.asyncio
async def test_embed_handler_setup_error_before_last_attempt_leaves_documents_for_retry():
    session = _session()
    session.rollback = AsyncMock()
    repo = MagicMock()
    repo.update = AsyncMock()

    def build(_session):
        raise RuntimeError("boom")

    handler = handlers.make_embed_documents_handler(build)
    with patch.object(handlers, "DocumentRepository", return_value=repo):
        with pytest.raises(RuntimeError):
            await handler(_embed_payload(), _ctx(_factory(session), attempt=1))
    repo.update.assert_not_awaited()
