"""Job handlers: thin wrappers around the evaluation and webhook business logic."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apex.jobs.context import Handler, JobContext
from apex.jobs.enqueue import (
    CONVERSATION_STATE_CLEANUP,
    RETENTION_PURGE,
    SCHEDULE_TICK,
    WEBHOOK_RETRY_SWEEP,
    webhook_delivery_enqueuer,
)
from apex import retention_worker
from apex.jobs.registry import build_handlers
from apex.repositories.schedule_repository import ScheduleRepository
from apex.services.schedule_service import ScheduleService
from apex.repositories.evaluation_repository import EvaluationRunRepository
from apex.repositories.webhook_repository import WebhookDeliveryRepository, WebhookRepository
from apex.services.chat_wiring import build_chat_service
from apex.services.webhook_service import WebhookService
from apex.storage.conversation_state_store import PostgresConversationStateStore

logger = logging.getLogger(__name__)

WEBHOOK_SWEEP_BATCH = 50


def needs_reset(attempt: int, run_status: str | None) -> bool:
    """A re-claimed job (attempt > 1) may find its run stuck in ``running`` after a crash."""
    return attempt > 1 and run_status == "running"


async def reset_reclaimed_run(
    session_factory: async_sessionmaker[AsyncSession], run_id: UUID, attempt: int
) -> bool:
    """Put a crashed ``running`` run back to ``pending`` so ``execute_run`` accepts it."""
    async with session_factory() as session:
        repo = EvaluationRunRepository(session)
        run = await repo.get(run_id)
        if run is None or not needs_reset(attempt, run.status):
            return False
        await repo.update(run_id, status="pending")
        await session.commit()
        return True


def make_evaluation_handler() -> Handler:
    """``evaluation_run`` handler."""

    async def handle(payload: dict, ctx: JobContext) -> None:
        from apex.worker import process_evaluation_job

        run_id = UUID(payload["run_id"])
        if await reset_reclaimed_run(ctx.session_factory, run_id, ctx.attempt):
            logger.warning("Evaluation run %s was running after a crash; re-running", run_id)
        await process_evaluation_job(
            run_id, ctx.session_factory, runtime_factory=ctx.runtime_factory
        )

    return handle


def _webhook_service(session: AsyncSession) -> WebhookService:
    return WebhookService(
        webhook_repo=WebhookRepository(session),
        delivery_repo=WebhookDeliveryRepository(session),
        enqueue=webhook_delivery_enqueuer(session),
    )


async def webhook_delivery_handler(payload: dict, ctx: JobContext) -> None:
    async with ctx.session_factory() as session:
        await _webhook_service(session).deliver(UUID(payload["delivery_id"]))
        await session.commit()


async def webhook_retry_sweep_handler(payload: dict, ctx: JobContext) -> None:
    """Deliver failed webhooks whose retry window has elapsed (DB-driven retries)."""
    async with ctx.session_factory() as session:
        svc = _webhook_service(session)
        due = await svc.delivery_repo.get_due_retries(limit=WEBHOOK_SWEEP_BATCH)
        if due:
            logger.info("Retrying %s webhook deliveries", len(due))
        for delivery in due:
            await svc.deliver(delivery.id)
        await session.commit()


ChatServiceBuilder = Callable[[AsyncSession, JobContext], Any]


def make_schedule_tick_handler(build_chat: ChatServiceBuilder) -> Handler:
    """Fire every due agent schedule; one failing schedule does not stop the others."""

    async def handle(payload: dict, ctx: JobContext) -> None:
        async with ctx.session_factory() as session:
            repo = ScheduleRepository(session)
            due = await repo.get_due(datetime.now(timezone.utc))
            if due:
                logger.info("Found %d due schedule(s)", len(due))
                svc = ScheduleService(repo)
                chat_service = build_chat(session, ctx)
                for schedule in due:
                    try:
                        await svc.fire(schedule, chat_service)
                    except Exception:
                        logger.exception("Schedule %s failed", schedule.id)
            await session.commit()

    return handle


def make_retention_handler() -> Handler:
    async def handle(payload: dict, ctx: JobContext) -> None:
        async with ctx.session_factory() as session:
            await retention_worker.run_once(session)

    return handle


async def conversation_state_cleanup_handler(payload: dict, ctx: JobContext) -> None:
    """Physically delete conversation state past its TTL (reads already treat it as missing)."""
    store = PostgresConversationStateStore(
        ctx.session_factory, ctx.settings.conversation_state_ttl_seconds
    )
    deleted = await store.delete_expired()
    if deleted:
        logger.info("Deleted %d expired conversation state row(s)", deleted)


def default_chat_service_builder(redis: Redis) -> ChatServiceBuilder:
    """Same wiring as the API; the embedding model loads once, on first use."""
    deps: dict[str, Any] = {}

    def build(session: AsyncSession, ctx: JobContext) -> Any:
        if not deps:
            from apex.ml.rag.embeddings import create_embedding_service_from_settings
            from apex.storage.vector_store import create_vector_store

            deps["embedding"] = create_embedding_service_from_settings()
            deps["vector_store"] = create_vector_store()
        return build_chat_service(
            session,
            vector_store=deps["vector_store"],
            embedding_service=deps["embedding"],
            runtime=ctx.runtime_factory(),
            redis=redis,
        )

    return build


def build_default_handlers(redis: Redis) -> dict[str, Handler]:
    return build_handlers(
        evaluation_run=make_evaluation_handler(),
        webhook_delivery=webhook_delivery_handler,
        **{
            WEBHOOK_RETRY_SWEEP: webhook_retry_sweep_handler,
            SCHEDULE_TICK: make_schedule_tick_handler(default_chat_service_builder(redis)),
            RETENTION_PURGE: make_retention_handler(),
            CONVERSATION_STATE_CLEANUP: conversation_state_cleanup_handler,
        },
    )
