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
from datetime import datetime, timezone
from uuid import UUID

from dotenv import load_dotenv

load_dotenv(override=True)

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from apex.core.config import settings
from apex.core.database import AsyncSessionLocal, close_db
from apex import retention_worker
from apex.repositories.evaluation_repository import (
    EvaluationRunRepository,
    EvaluationScoreRepository,
    SavedConversationRepository,
)
from apex.runtime.contract import AgentRuntime
from apex.runtime.factory import build_runtime
from apex.services.evaluation_service import EvaluationService
from apex.storage.conversation_state_store import ConversationStateStore
from apex.utils.logging import setup_logging

logger = logging.getLogger(__name__)

async def _maybe_run_retention(redis: Redis) -> None:
    """Run the retention worker once per calendar day (UTC), guarded by a Redis timestamp key."""
    today_iso = datetime.now(timezone.utc).date().isoformat()
    last_run = await redis.get("apex:retention:last_run")
    if last_run == today_iso:
        return
    try:
        async with AsyncSessionLocal() as session:
            await retention_worker.run_once(session, redis)
        await redis.set("apex:retention:last_run", today_iso)
        logger.info("Retention worker completed for %s", today_iso)
    except Exception:
        logger.exception("Retention worker failed")


async def process_evaluation_job(
    run_id: UUID,
    redis: Redis,
    session_factory: Callable[[], AsyncSession] = AsyncSessionLocal,
    runtime_factory: Callable[[], AgentRuntime] = build_runtime,
) -> None:
    """Execute one evaluation run and persist its scores; mark the run failed on error."""
    async with session_factory() as session:
        try:
            run_repo = EvaluationRunRepository(session)
            score_repo = EvaluationScoreRepository(session)
            saved_conv_repo = SavedConversationRepository(session)
            store = ConversationStateStore(
                redis,
                ttl_seconds=settings.conversation_state_ttl_seconds,
            )
            svc = EvaluationService(
                run_repo=run_repo,
                score_repo=score_repo,
                conversation_state_store=store,
                saved_conversation_repo=saved_conv_repo,
                runtime=runtime_factory(),
            )
            await svc.execute_run(run_id)
            await session.commit()
            logger.info("Completed evaluation run %s", run_id)
        except Exception as e:
            await session.rollback()
            logger.exception("Evaluation run %s failed: %s", run_id, e)
            try:
                run_repo = EvaluationRunRepository(session)
                await run_repo.update(
                    run_id,
                    status="failed",
                    error_message=str(e),
                )
                await session.commit()
            except Exception:
                await session.rollback()


async def _retention_loop(redis: Redis, shutdown: asyncio.Event) -> None:
    while not shutdown.is_set():
        await _maybe_run_retention(redis)
        try:
            await asyncio.wait_for(shutdown.wait(), timeout=60)
        except asyncio.TimeoutError:
            pass


async def main() -> None:
    """Run the job worker (all job types) plus the daily retention check."""
    from apex.jobs.handlers import build_default_handlers
    from apex.jobs.worker import run_worker

    setup_logging(debug=settings.debug, log_level=settings.log_level)
    logger.info("Job worker starting")

    redis = Redis.from_url(settings.redis_url, encoding="utf-8", decode_responses=True)
    shutdown = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, shutdown.set)

    retention = asyncio.create_task(_retention_loop(redis, shutdown))
    try:
        await run_worker(
            handlers=build_default_handlers(redis),
            session_factory=AsyncSessionLocal,
            settings=settings,
            runtime_factory=build_runtime,
            shutdown=shutdown,
        )
    finally:
        shutdown.set()
        await retention
        await redis.aclose()
        await close_db()
        logger.info("Job worker stopped")


if __name__ == "__main__":
    asyncio.run(main())
