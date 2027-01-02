"""
Job worker entry point (`python -m apex.worker`) and the evaluation job body.

Run with: python -m apex.worker

Uses same env as API: DATABASE_URL, REDIS_URL, judge API keys (e.g. OPENAI_API_KEY).
"""

from __future__ import annotations

import asyncio
import logging
import signal
from collections.abc import Callable
from uuid import UUID

from opentelemetry.trace import Tracer
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from apex.core.config import settings
from apex.core.error_safety import redact_secrets, safe_error_message
from apex.core.database import AsyncSessionLocal, close_db, engine
from apex.core.telemetry import setup_telemetry_safely, shutdown_provider
from apex.repositories.connection_repository import ConnectionRepository
from apex.services.connection_keys import ConnectionKeyHealth
from apex.repositories.evaluation_repository import (
    EvaluationRunRepository,
    EvaluationScoreRepository,
    SavedConversationRepository,
)
from apex.runtime.contract import AgentRuntime
from apex.runtime.factory import build_runtime
from apex.runtime.tracing import tracer_from
from apex.services.evaluation_service import EvaluationService
from apex.services.replay_service import ReplayService
from apex.storage.conversation_state_store import ConversationStateStore
from apex.storage.conversation_state_store import build_conversation_state_store
from apex.services.embedding_model_check import warn_on_embedding_model_mismatch
from apex.utils.logging import setup_logging

logger = logging.getLogger(__name__)

ReplayBuilder = Callable[[AsyncSession, ConversationStateStore], ReplayService]

async def process_evaluation_job(
    run_id: UUID,
    session_factory: Callable[[], AsyncSession] = AsyncSessionLocal,
    runtime_factory: Callable[[], AgentRuntime] = build_runtime,
    replay_builder: ReplayBuilder | None = None,
) -> None:
    """Execute one evaluation run and persist its scores; mark the run failed on error.

    ``replay_builder`` wires the replay service for runs that ask the agent again.
    """
    async with session_factory() as session:
        try:
            run_repo = EvaluationRunRepository(session)
            score_repo = EvaluationScoreRepository(session)
            saved_conv_repo = SavedConversationRepository(session)
            store = build_conversation_state_store(
                settings.conversation_state_backend,
                session_factory,  # type: ignore[arg-type]
                settings.conversation_state_ttl_seconds,
            )
            svc = EvaluationService(
                run_repo=run_repo,
                score_repo=score_repo,
                conversation_state_store=store,
                saved_conversation_repo=saved_conv_repo,
                runtime=runtime_factory(),
                connection_repo=ConnectionRepository(session),
                key_health=ConnectionKeyHealth(session_factory),
                replay_service=replay_builder(session, store) if replay_builder else None,
            )
            await svc.execute_run(run_id)
            await session.commit()
            logger.info("Completed evaluation run %s", run_id)
        except Exception as e:
            await session.rollback()
            logger.exception("Evaluation run %s failed: %s", run_id, redact_secrets(str(e)))
            try:
                run_repo = EvaluationRunRepository(session)
                await run_repo.update(
                    run_id,
                    status="failed",
                    error_message=safe_error_message(e),
                )
                await session.commit()
            except Exception:
                await session.rollback()


def traced_runtime_factory(tracer: Tracer) -> Callable[[], AgentRuntime]:
    """Runtime factory whose runtimes emit their spans through ``tracer``."""
    return lambda: build_runtime(tracer=tracer)


async def main() -> None:
    """Run the job worker (all job types, periodic ones included) incl. schedules and retention."""
    from apex.jobs.handlers import build_default_handlers
    from apex.jobs.worker import run_worker

    setup_logging(debug=settings.debug, log_level=settings.log_level)
    logger.info("Job worker starting (features: %s)", ", ".join(sorted(settings.features)) or "none")
    await warn_on_embedding_model_mismatch(AsyncSessionLocal, settings.embedding_model)

    provider = setup_telemetry_safely(None, engine, settings, instrument_db=False)
    tracer = tracer_from(provider)
    redis = Redis.from_url(settings.redis_url, encoding="utf-8", decode_responses=True)
    shutdown = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, shutdown.set)

    try:
        await run_worker(
            handlers=build_default_handlers(redis, tracer),
            session_factory=AsyncSessionLocal,
            settings=settings,
            runtime_factory=traced_runtime_factory(tracer),
            shutdown=shutdown,
        )
    finally:
        shutdown.set()
        await shutdown_provider(provider)
        await redis.aclose()
        await close_db()
        logger.info("Job worker stopped")


if __name__ == "__main__":
    asyncio.run(main())
