"""Enqueue helpers bound to a session: the job row joins the caller's transaction."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from apex.repositories.job_repository import JobRepository

EVALUATION_RUN = "evaluation_run"
WEBHOOK_DELIVERY = "webhook_delivery"
WEBHOOK_RETRY_SWEEP = "webhook_retry_sweep"
SCHEDULE_TICK = "schedule_tick"
RETENTION_PURGE = "retention_purge"
CONVERSATION_STATE_CLEANUP = "conversation_state_cleanup"
JOBS_PURGE = "jobs_purge"
EMBED_DOCUMENTS = "embed_documents"
SUITE_RUN = "suite_run"

# Crash recovery only: failed runs are marked failed by the handler, not retried.
EVALUATION_MAX_ATTEMPTS = 3
# Transient embedding errors (TEI cold start, outage) are retried by the queue; the handler marks
# the documents failed on the last attempt.
EMBED_DOCUMENTS_MAX_ATTEMPTS = 3
# A change starts one suite run per suite after this delay; more changes meanwhile join that job
# (the run then sees the latest draft or knowledge).
RUN_ON_CHANGE_DEBOUNCE = timedelta(minutes=5)


async def enqueue_suite_run(
    session: AsyncSession, suite_id: UUID, organization_id: UUID, target: str, check: bool
) -> None:
    """Debounced: one queued job per suite, target and kind."""
    await JobRepository(session).enqueue(
        SUITE_RUN,
        {
            "suite_id": str(suite_id),
            "organization_id": str(organization_id),
            "target": target,
            "check": check,
        },
        organization_id=organization_id,
        dedupe_key=f"{SUITE_RUN}:{suite_id}:{target}:{'check' if check else 'run'}",
        max_attempts=1,
        run_after=datetime.now(timezone.utc) + RUN_ON_CHANGE_DEBOUNCE,
    )


async def enqueue_evaluation_run(
    session: AsyncSession, run_id: UUID, organization_id: UUID | None = None
) -> None:
    await JobRepository(session).enqueue(
        EVALUATION_RUN,
        {"run_id": str(run_id)},
        organization_id=organization_id,
        max_attempts=EVALUATION_MAX_ATTEMPTS,
    )


async def enqueue_embed_documents(
    session: AsyncSession,
    knowledge_base_id: UUID,
    document_ids: list[UUID],
    organization_id: UUID | None = None,
) -> None:
    await JobRepository(session).enqueue(
        EMBED_DOCUMENTS,
        {
            "knowledge_base_id": str(knowledge_base_id),
            "document_ids": [str(i) for i in document_ids],
        },
        organization_id=organization_id,
        max_attempts=EMBED_DOCUMENTS_MAX_ATTEMPTS,
    )


def webhook_delivery_enqueuer(session: AsyncSession) -> Callable[[UUID], Awaitable[None]]:
    async def enqueue(delivery_id: UUID) -> None:
        await JobRepository(session).enqueue(WEBHOOK_DELIVERY, {"delivery_id": str(delivery_id)})

    return enqueue
