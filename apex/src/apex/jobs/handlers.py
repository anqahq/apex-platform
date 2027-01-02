"""Job handlers: thin wrappers around the evaluation and webhook business logic."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol
from uuid import UUID

from opentelemetry.trace import Tracer
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from apex.core.config import settings
from apex.jobs.context import Handler, JobContext
from apex.jobs.enqueue import (
    CONVERSATION_STATE_CLEANUP,
    EMBED_DOCUMENTS,
    EMBED_DOCUMENTS_MAX_ATTEMPTS,
    JOBS_PURGE,
    RETENTION_PURGE,
    SCHEDULE_TICK,
    SUITE_RUN,
    WEBHOOK_RETRY_SWEEP,
)
from apex import retention_worker
from apex.jobs.registry import build_handlers
from apex.repositories.schedule_repository import ScheduleRepository
from apex.services.schedule_service import ScheduledRun, ScheduleService
from apex.repositories.embedding_meta_repository import EmbeddingMetaRepository
from apex.repositories.job_repository import JobRepository
from apex.repositories.knowledge_repository import DocumentRepository, KnowledgeBaseRepository
from apex.repositories.agent_repository import AgentRepository
from apex.repositories.agent_version_repository import AgentVersionRepository
from apex.repositories.model_ref_repository import ModelRefRepository
from apex.repositories.tool_repository import ToolRepository
from apex.guardrails.bootstrap import build_guardrail_registry
from apex.repositories.connection_repository import ConnectionRepository
from apex.core.exceptions import NotFoundError, ValidationError
from apex.services.agent_overlay import AgentConfigResolver
from apex.services.check_wiring import build_check_service
from apex.services.guardrail_service import GuardrailService
from apex.services.replay_service import ReplayService
from apex.storage.conversation_state_store import ConversationStateStore
from apex.services.embedding_errors import embedding_failure_message
from apex.services.knowledge_service import (
    DOCUMENT_STATUS_FAILED,
    DOCUMENT_STATUS_PROCESSING,
    KnowledgeService,
)
from apex.services.chat_wiring import build_chat_service
from apex.services.webhook_service import WebhookService
from apex.services.webhook_wiring import build_webhook_service
from apex.storage.conversation_state_store import PostgresConversationStateStore
from apex.storage.vector_store import create_vector_store

logger = logging.getLogger(__name__)

WEBHOOK_SWEEP_BATCH = 50


def _replay_guardrails(session: AsyncSession) -> GuardrailService:
    """The same providers as live chat (``build_guardrail_registry``), so replays compare like with like."""
    return GuardrailService(
        registry=build_guardrail_registry(), connection_repo=ConnectionRepository(session)
    )


def make_evaluation_handler(build_chat: ChatServiceBuilder | None = None) -> Handler:
    """``evaluation_run`` handler; ``build_chat`` lets runs replay conversations through the agent."""

    async def handle(payload: dict, ctx: JobContext) -> None:
        from apex.worker import process_evaluation_job

        def replay_builder(session: AsyncSession, store: ConversationStateStore) -> ReplayService:
            assert build_chat is not None
            return ReplayService(
                chat=build_chat(session, ctx, store, _replay_guardrails(session)),
                store=store,
                resolver=AgentConfigResolver(
                    agent_repo=AgentRepository(session),
                    model_ref_repo=ModelRefRepository(session),
                    tool_repo=ToolRepository(session),
                    version_repo=AgentVersionRepository(session),
                ),
            )

        run_id = UUID(payload["run_id"])
        await process_evaluation_job(
            run_id,
            ctx.session_factory,
            runtime_factory=ctx.runtime_factory,
            replay_builder=replay_builder if build_chat else None,
        )
        await _finalize_checks(run_id, ctx)

    return handle


async def _finalize_checks(run_id: UUID, ctx: JobContext) -> None:
    """Complete and announce the checks this run was the last open run of; never fails the job."""
    async with ctx.session_factory() as session:
        try:
            await build_check_service(session, ctx.runtime_factory()).finalize_for_run(run_id)
            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception("Could not finalize checks of run %s", run_id)


def make_suite_run_handler() -> Handler:
    """``suite_run`` handler: the run-on-change job starts a check or a plain run of a suite."""

    async def handle(payload: dict, ctx: JobContext) -> None:
        async with ctx.session_factory() as session:
            try:
                await build_check_service(session, ctx.runtime_factory()).run_on_change(
                    UUID(payload["suite_id"]),
                    UUID(payload["organization_id"]),
                    payload["target"],
                    bool(payload["check"]),
                )
                await session.commit()
            except (NotFoundError, ValidationError) as exc:
                await session.rollback()
                logger.info("Skipped run on change for suite %s: %s", payload["suite_id"], exc)
            except Exception:
                await session.rollback()
                raise

    return handle


class EmbeddingFinalizer(Protocol):
    async def finalize_embeddings_for_documents(
        self, knowledge_base_id: UUID, document_ids: list[UUID], *, final_attempt: bool = True
    ) -> None: ...


KnowledgeServiceBuilder = Callable[[AsyncSession], EmbeddingFinalizer]
WorkerDeps = Callable[[], dict[str, Any]]


def lazy_worker_deps() -> WorkerDeps:
    """Embedding service and vector store, built once on first use and shared by the handlers."""
    deps: dict[str, Any] = {}

    def get() -> dict[str, Any]:
        if not deps:
            from apex.ml.rag.embeddings import create_embedding_service_from_settings

            deps["embedding"] = create_embedding_service_from_settings()
            deps["vector_store"] = create_vector_store()
        return deps

    return get


def default_knowledge_service_builder(get_deps: WorkerDeps | None = None) -> KnowledgeServiceBuilder:
    """KnowledgeService wiring for the worker; the embedding model loads once, on first use."""
    get_deps = get_deps or lazy_worker_deps()

    def build(session: AsyncSession) -> EmbeddingFinalizer:
        deps = get_deps()
        return KnowledgeService(
            knowledge_base_repo=KnowledgeBaseRepository(session),
            document_repo=DocumentRepository(session),
            tool_repo=ToolRepository(session),
            vector_store=deps["vector_store"],
            embedding_service=deps["embedding"],
            embedding_meta_repo=EmbeddingMetaRepository(session),
            embedding_model_id=settings.embedding_model,
        )

    return build


async def _fail_processing_documents(
    ctx: JobContext, knowledge_base_id: UUID, document_ids: list[UUID], message: str
) -> None:
    """Last-resort: no document may stay ``processing`` once the job gives up."""
    async with ctx.session_factory() as session:
        repo = DocumentRepository(session)
        for doc in await repo.get_by_ids(document_ids):
            if doc.knowledge_base_id == knowledge_base_id and doc.status == DOCUMENT_STATUS_PROCESSING:
                await repo.update(
                    doc.id, status=DOCUMENT_STATUS_FAILED, status_message=message, vector_id=None
                )
        await session.commit()


def make_embed_documents_handler(build_service: KnowledgeServiceBuilder) -> Handler:
    """``embed_documents`` handler: embed the chunk rows and mark them ready or failed.

    Transient errors raise so the queue retries; on the final attempt the documents are
    marked failed whatever went wrong (including service setup).
    """

    async def handle(payload: dict, ctx: JobContext) -> None:
        knowledge_base_id = UUID(payload["knowledge_base_id"])
        document_ids = [UUID(i) for i in payload["document_ids"]]
        final_attempt = ctx.attempt >= EMBED_DOCUMENTS_MAX_ATTEMPTS
        async with ctx.session_factory() as session:
            try:
                await build_service(session).finalize_embeddings_for_documents(
                    knowledge_base_id, document_ids, final_attempt=final_attempt
                )
                await session.commit()
            except Exception as exc:
                await session.rollback()
                if final_attempt:
                    logger.exception("embed_documents gave up for KB %s", knowledge_base_id)
                    await _fail_processing_documents(
                        ctx, knowledge_base_id, document_ids, embedding_failure_message(exc)
                    )
                raise

    return handle


def _webhook_service(session: AsyncSession) -> WebhookService:
    return build_webhook_service(session)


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


ChatServiceBuilder = Callable[..., Any]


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


def default_chat_service_builder(
    redis: Redis, get_deps: WorkerDeps | None = None, tracer: Tracer | None = None
) -> ChatServiceBuilder:
    """Same wiring as the API; the embedding model loads once, on first use."""
    get_deps = get_deps or lazy_worker_deps()

    def build(
        session: AsyncSession,
        ctx: JobContext,
        store: Any = None,
        guardrail_service: GuardrailService | None = None,
    ) -> Any:
        deps = get_deps()
        return build_chat_service(
            session,
            conversation_state_store=store,
            guardrail_service=guardrail_service,
            vector_store=deps["vector_store"],
            embedding_service=deps["embedding"],
            runtime=ctx.runtime_factory(),
            redis=redis,
            tracer=tracer,
        )

    return build


def build_default_handlers(redis: Redis, tracer: Tracer | None = None) -> dict[str, Handler]:
    get_deps = lazy_worker_deps()
    build_chat = default_chat_service_builder(redis, get_deps, tracer)
    return build_handlers(
        evaluation_run=make_evaluation_handler(build_chat),
        webhook_delivery=webhook_delivery_handler,
        **{
            EMBED_DOCUMENTS: make_embed_documents_handler(
                default_knowledge_service_builder(get_deps)
            ),
            WEBHOOK_RETRY_SWEEP: webhook_retry_sweep_handler,
            SCHEDULE_TICK: make_schedule_tick_handler(build_chat),
            RETENTION_PURGE: make_retention_handler(),
            CONVERSATION_STATE_CLEANUP: conversation_state_cleanup_handler,
            JOBS_PURGE: make_jobs_purge_handler(),
            SUITE_RUN: make_suite_run_handler(),
        },
    )
