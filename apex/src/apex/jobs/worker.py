"""Single worker: claim -> run handler -> complete/fail, with heartbeat and graceful shutdown."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import AbstractSet, Any, Awaitable, Callable, Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apex.jobs.context import HandlerRegistry, JobContext
from apex.jobs.enqueue import (
    CONVERSATION_STATE_CLEANUP,
    JOBS_PURGE,
    RETENTION_PURGE,
    SCHEDULE_TICK,
    WEBHOOK_RETRY_SWEEP,
)
from apex.jobs.registry import PeriodicJob, utc_day_key, due_periodic_types, validate_periodic
from apex.repositories.job_repository import JobRepository
from apex.runtime.contract import AgentRuntime

logger = logging.getLogger(__name__)

HEARTBEAT_PATH = Path("/tmp/apex-worker-heartbeat")
LEASE_SECONDS = 300
POLL_INTERVAL = 2.0
HEARTBEAT_INTERVAL = 15.0

# (job_type, interval): the one table of periodic jobs. Handlers are added with their tasks.
# The sweep must run at least as often as the smallest webhook backoff (60 s).
PERIODIC_JOBS: tuple[PeriodicJob, ...] = (
    PeriodicJob(WEBHOOK_RETRY_SWEEP, timedelta(seconds=30)),
    PeriodicJob(SCHEDULE_TICK, timedelta(seconds=30)),
    PeriodicJob(CONVERSATION_STATE_CLEANUP, timedelta(hours=1)),
    PeriodicJob(JOBS_PURGE, timedelta(days=1), dedupe_key=utc_day_key(JOBS_PURGE)),
    PeriodicJob(RETENTION_PURGE, timedelta(days=1), dedupe_key=utc_day_key(RETENTION_PURGE)),
)

# Periodic job types that only run when their feature switch is on.
JOB_FEATURE: dict[str, str] = {
    WEBHOOK_RETRY_SWEEP: "webhooks",
    SCHEDULE_TICK: "schedules",
    RETENTION_PURGE: "retention",
}


def periodic_jobs_for(
    features: AbstractSet[str], table: Sequence[PeriodicJob] = PERIODIC_JOBS
) -> tuple[PeriodicJob, ...]:
    """The periodic jobs whose feature (if any) is enabled."""
    return tuple(p for p in table if JOB_FEATURE.get(p.job_type) in (None, *features))



def beat(path: Path = HEARTBEAT_PATH) -> None:
    path.write_text(str(time.time()))


def heartbeat_age(path: Path = HEARTBEAT_PATH, now: float | None = None) -> float:
    """Seconds since the last heartbeat (``inf`` if missing). Usable from a Docker healthcheck."""
    try:
        return (now or time.time()) - path.stat().st_mtime
    except OSError:
        return float("inf")


async def beat_while_running(path: Path, interval: float) -> None:
    """Keep the heartbeat fresh until cancelled (a job may run for minutes)."""
    while True:
        beat(path)
        await asyncio.sleep(interval)


async def renew_lease_while_running(
    extend_lease: Callable[[], Awaitable[bool]], interval: float, job_id: UUID
) -> None:
    """Renew the job lease every ``interval`` seconds until cancelled; warn if it was lost."""
    while True:
        await asyncio.sleep(interval)
        try:
            if not await extend_lease():
                logger.warning("job %s lost its lease (no longer running for this worker)", job_id)
        except Exception:  # noqa: BLE001 - a DB hiccup must not kill the job; retry next tick
            logger.exception("job %s lease renewal failed", job_id)


async def enqueue_periodic(
    session: AsyncSession, table: Sequence[PeriodicJob], now: datetime
) -> list[str]:
    """Enqueue each periodic job that has not been created within its interval."""
    repo = JobRepository(session)
    last = {p.job_type: await repo.last_created_at(p.job_type) for p in table}
    due = due_periodic_types(table, last, now)
    keys = {p.job_type: p.key(now) for p in table}
    for job_type in due:
        await repo.enqueue(job_type, {}, dedupe_key=keys[job_type])
    return due


async def run_one(
    *,
    worker_id: str,
    handlers: HandlerRegistry,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Any,
    runtime_factory: Callable[[], AgentRuntime],
    lease_seconds: int = LEASE_SECONDS,
    heartbeat_path: Path = HEARTBEAT_PATH,
    heartbeat_interval: float = HEARTBEAT_INTERVAL,
) -> bool:
    """Claim and process one job. Returns False when nothing was due."""
    async with session_factory() as session:
        repo = JobRepository(session)
        job = await repo.claim(worker_id, list(handlers), lease_seconds)
        await session.commit()
        if job is None:
            return False
        job_id: UUID = job.id
        job_type, payload, attempt = job.type, dict(job.payload or {}), job.attempts

    async def extend_lease() -> bool:
        async with session_factory() as s:
            renewed = await JobRepository(s).extend_lease(job_id, worker_id, lease_seconds)
            await s.commit()
            return renewed

    ctx = JobContext(session_factory, settings, attempt, runtime_factory, extend_lease)
    error: str | None = None
    beater = asyncio.create_task(beat_while_running(heartbeat_path, heartbeat_interval))
    renewer = asyncio.create_task(renew_lease_while_running(extend_lease, lease_seconds / 3, job_id))
    try:
        await handlers[job_type](payload, ctx)
    except Exception as exc:  # noqa: BLE001 - any handler failure is a failed attempt
        logger.exception("job %s (%s) failed", job_id, job_type)
        error = f"{type(exc).__name__}: {exc}"
    finally:
        beater.cancel()
        renewer.cancel()

    async with session_factory() as session:
        repo = JobRepository(session)
        fresh = await repo.get(job_id)
        if fresh is not None and fresh.status == "running" and fresh.locked_by == worker_id:
            if error is None:
                await repo.complete(fresh)
            else:
                await repo.fail(fresh, error)
        await session.commit()
    return True


async def run_worker(
    *,
    handlers: HandlerRegistry,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Any,
    runtime_factory: Callable[[], AgentRuntime],
    periodic: Sequence[PeriodicJob] | None = None,
    shutdown: asyncio.Event,
    heartbeat_path: Path = HEARTBEAT_PATH,
    poll_interval: float = POLL_INTERVAL,
) -> None:
    periodic = periodic_jobs_for(settings.features) if periodic is None else periodic
    validate_periodic(periodic, handlers)
    worker_id = f"{os.uname().nodename}:{os.getpid()}"
    while not shutdown.is_set():
        beat(heartbeat_path)
        try:
            async with session_factory() as session:
                await JobRepository(session).release_expired_leases()
                await enqueue_periodic(session, periodic, datetime.now(timezone.utc))
                await session.commit()
            worked = await run_one(
                worker_id=worker_id,
                handlers=handlers,
                session_factory=session_factory,
                settings=settings,
                runtime_factory=runtime_factory,
                heartbeat_path=heartbeat_path,
            )
        except Exception:  # noqa: BLE001 - keep the loop alive across DB hiccups
            logger.exception("worker loop error")
            worked = False
        if not worked:
            try:
                await asyncio.wait_for(shutdown.wait(), timeout=poll_interval)
            except asyncio.TimeoutError:
                pass

