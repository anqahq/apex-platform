"""Job handlers: thin wrappers around the evaluation and webhook business logic."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from apex.jobs.context import Handler, JobContext
from apex.jobs.enqueue import (
    CONVERSATION_STATE_CLEANUP,
    EMBED_DOCUMENTS,
    JOBS_PURGE,
    RETENTION_PURGE,
    SCHEDULE_TICK,
    WEBHOOK_RETRY_SWEEP,
    webhook_delivery_enqueuer,
)
from apex import retention_worker
from apex.jobs.registry import build_handlers
from apex.repositories.schedule_repository import ScheduleRepository
from apex.services.schedule_service import ScheduledRun, ScheduleService
from apex.repositories.job_repository import JobRepository
from apex.repositories.knowledge_repository import DocumentRepository, KnowledgeBaseRepository
from apex.repositories.tool_repository import ToolRepository
from apex.services.knowledge_service import KnowledgeService
from apex.repositories.webhook_repository import WebhookDeliveryRepository, WebhookRepository
from apex.services.chat_wiring import build_chat_service
from apex.services.webhook_service import WebhookService
from apex.storage.conversation_state_store import PostgresConversationStateStore
from apex.storage.vector_store import create_vector_store

logger = logging.getLogger(__name__)

WEBHOOK_SWEEP_BATCH = 50


def make_evaluation_handler() -> Handler:
    """``evaluation_run`` handler."""

    async def handle(payload: dict, ctx: JobContext) -> None:
        from apex.worker import process_evaluation_job

        await process_evaluation_job(
            UUID(payload["run_id"]), ctx.session_factory, runtime_factory=ctx.runtime_factory
        )

    return handle


class EmbeddingFinalizer(Protocol):
    async def finalize_embeddings_for_documents(
        self, knowledge_base_id: UUID, document_ids: list[UUID]
    ) -> None: ...


KnowledgeServiceBuilder = Callable[[AsyncSession], EmbeddingFinalizer]


def default_knowledge_service_builder() -> KnowledgeServiceBuilder:
    """KnowledgeService wiring for the worker; the embedding model loads once, on first use."""
    deps: dict[str, Any] = {}

    def build(session: AsyncSession) -> EmbeddingFinalizer:
        from apex.ml.rag.embeddings import create_embedding_service_from_settings

        if not deps:
            deps["embedding"] = create_embedding_service_from_settings()
        return KnowledgeService(
            knowledge_base_repo=KnowledgeBaseRepository(session),
            document_repo=DocumentRepository(session),
            tool_repo=ToolRepository(session),
            vector_store=create_vector_store(),
            embedding_service=deps["embedding"],
        )

    return build


def make_embed_documents_handler(build_service: KnowledgeServiceBuilder) -> Handler:
    """``embed_documents`` handler: embed the chunk rows and mark them ready or failed."""

    async def handle(payload: dict, ctx: JobContext) -> None:
        document_ids = [UUID(i) for i in payload["document_ids"]]
        async with ctx.session_factory() as session:
            try:
                await build_service(session).finalize_embeddings_for_documents(
                    UUID(payload["knowledge_base_id"]), document_ids
                )
                await session.commit()
            except Exception:
                await session.rollback()
                raise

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
    """Deliver failed webhooks whose retry window has elapsed (DB-driven retries).

    Due rows are claimed and committed first, so a concurrent or overlong sweep
    does not POST the same delivery twice.
    """
    async with ctx.session_factory() as session:
        svc = _webhook_service(session)
        due = await svc.delivery_repo.get_due_retries(limit=WEBHOOK_SWEEP_BATCH)
        ids = [d.id for d in due]
        await session.commit()
        if ids:
            logger.info("Retrying %s webhook deliveries", len(ids))
        for delivery_id in ids:
            await svc.deliver(delivery_id)
            await session.commit()


ChatServiceBuilder = Callable[[AsyncSession, JobContext], Any]


async def _claim_and_stamp(
    ctx: JobContext, schedule_id: UUID, now: datetime
) -> ScheduledRun | None:
    """Lock the schedule, move ``next_run_at`` forward and commit before anything runs."""
    async with ctx.session_factory() as session:
        repo = ScheduleRepository(session)
        schedule = await repo.claim_due(schedule_id, now)
        if schedule is None:
            return None
        run = await ScheduleService(repo).stamp(schedule)
        await session.commit()
        return run


async def _execute_schedule(
    ctx: JobContext, run: ScheduledRun, build_chat: ChatServiceBuilder
) -> None:
    """Run the agent in its own session so a failure cannot affect other schedules."""
    async with ctx.session_factory() as session:
        try:
            await ScheduleService(ScheduleRepository(session)).execute(
                run, build_chat(session, ctx)
            )
            await session.commit()
        except Exception:
            await session.rollback()
            raise


def make_schedule_tick_handler(build_chat: ChatServiceBuilder) -> Handler:
    """Fire every due agent schedule; one failing schedule does not stop the others."""

    async def handle(payload: dict, ctx: JobContext) -> None:
        now = datetime.now(timezone.utc)
        async with ctx.session_factory() as session:
            due_ids = [s.id for s in await ScheduleRepository(session).get_due(now)]
        if due_ids:
            logger.info("Found %d due schedule(s)", len(due_ids))
        for schedule_id in due_ids:
            try:
                run = await _claim_and_stamp(ctx, schedule_id, now)
                if run is not None:
                    await _execute_schedule(ctx, run, build_chat)
            except Exception:
                logger.exception("Schedule %s failed", schedule_id)

    return handle


def make_retention_handler() -> Handler:
    async def handle(payload: dict, ctx: JobContext) -> None:
        async with ctx.session_factory() as session:
            await retention_worker.run_once(session)

    return handle


def make_jobs_purge_handler() -> Handler:
    """Delete succeeded/dead jobs older than ``settings.jobs_retention_days``."""

    async def handle(payload: dict, ctx: JobContext) -> None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=ctx.settings.jobs_retention_days)
        async with ctx.session_factory() as session:
            deleted = await JobRepository(session).delete_finished_before(cutoff)
            await session.commit()
        if deleted:
            logger.info("Purged %d finished job(s)", deleted)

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
            EMBED_DOCUMENTS: make_embed_documents_handler(default_knowledge_service_builder()),
            WEBHOOK_RETRY_SWEEP: webhook_retry_sweep_handler,
            SCHEDULE_TICK: make_schedule_tick_handler(default_chat_service_builder(redis)),
            RETENTION_PURGE: make_retention_handler(),
            CONVERSATION_STATE_CLEANUP: conversation_state_cleanup_handler,
            JOBS_PURGE: make_jobs_purge_handler(),
        },
    )
