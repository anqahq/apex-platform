"""Repository for the durable job queue. The caller owns the transaction and commits."""

from datetime import datetime, timedelta, timezone
from typing import Optional, Sequence
from uuid import UUID

from sqlalchemy import delete, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from apex.models.job import Job
from apex.repositories.base import BaseRepository
from apex.services import job_policy


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class JobRepository(BaseRepository[Job]):
    def __init__(self, session: AsyncSession):
        super().__init__(Job, session)

    async def enqueue(
        self,
        type: str,
        payload: Optional[dict] = None,
        *,
        organization_id: Optional[UUID] = None,
        dedupe_key: Optional[str] = None,
        max_attempts: int = 5,
        run_after: Optional[datetime] = None,
    ) -> Job:
        """Insert a queued job in the caller's transaction.

        With ``dedupe_key`` an active (queued/running) job of the same type is returned
        instead of inserting a second one.
        """
        values = dict(
            type=type,
            payload=payload or {},
            status=job_policy.QUEUED,
            attempts=0,
            max_attempts=max_attempts,
            run_after=run_after or _utcnow(),
            organization_id=organization_id,
            dedupe_key=dedupe_key,
        )
        if dedupe_key is None:
            return await self.create(**values)

        stmt = (
            pg_insert(Job)
            .values(**values)
            .on_conflict_do_nothing(
                index_elements=["type", "dedupe_key"],
                index_where=text("status IN ('queued', 'running') AND dedupe_key IS NOT NULL"),
            )
            .returning(Job.id)
        )
        new_id = (await self.session.execute(stmt)).scalar_one_or_none()
        if new_id is not None:
            job = await self.get(new_id)
            assert job is not None
            return job
        existing = await self.session.execute(
            select(Job).where(
                Job.type == type,
                Job.dedupe_key == dedupe_key,
                Job.status.in_(job_policy.ACTIVE_STATUSES),
            )
        )
        return existing.scalar_one()

    async def claim(
        self,
        worker_id: str,
        types: Sequence[str],
        lease_seconds: int,
        now: Optional[datetime] = None,
    ) -> Optional[Job]:
        """Lock the oldest due job of ``types`` (FOR UPDATE SKIP LOCKED) and lease it."""
        now = now or _utcnow()
        result = await self.session.execute(
            select(Job)
            .where(
                Job.status == job_policy.QUEUED,
                Job.run_after <= now,
                Job.type.in_(list(types)),
            )
            .order_by(Job.run_after, Job.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        job = result.scalar_one_or_none()
        if job is None:
            return None
        job.status = job_policy.RUNNING
        job.attempts += 1
        job.locked_by = worker_id
        job.locked_until = now + timedelta(seconds=lease_seconds)
        await self.session.flush()
        return job

    async def complete(self, job: Job) -> Job:
        job.status = job_policy.SUCCEEDED
        job.locked_by = None
        job.locked_until = None
        job.last_error = None
        await self.session.flush()
        return job

    async def fail(self, job: Job, error: str, now: Optional[datetime] = None) -> Job:
        """Requeue with exponential backoff, or mark ``dead`` once attempts are used up."""
        decision = job_policy.decide_failure(job.attempts, job.max_attempts, now or _utcnow())
        job.status = decision.status
        if decision.run_after is not None:
            job.run_after = decision.run_after
        job.locked_by = None
        job.locked_until = None
        job.last_error = job_policy.sanitize_error(error)
        await self.session.flush()
        return job

    async def release_expired_leases(self, now: Optional[datetime] = None) -> int:
        """Treat running jobs whose lease ran out as failed attempts. Returns the count."""
        now = now or _utcnow()
        result = await self.session.execute(
            select(Job)
            .where(Job.status == job_policy.RUNNING, Job.locked_until < now)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        jobs = [
            j for j in result.scalars().all()
            if job_policy.lease_expired(j.status, j.locked_until, now)
        ]
        for job in jobs:
            await self.fail(job, "lease expired", now)
        return len(jobs)

    async def extend_lease(
        self, job_id: UUID, worker_id: str, lease_seconds: int, now: Optional[datetime] = None
    ) -> bool:
        """Push ``locked_until`` forward while the job is still running for ``worker_id``."""
        result = await self.session.execute(
            update(Job)
            .where(Job.id == job_id, Job.status == job_policy.RUNNING, Job.locked_by == worker_id)
            .values(locked_until=(now or _utcnow()) + timedelta(seconds=lease_seconds))
        )
        await self.session.flush()
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def last_created_at(self, type: str) -> Optional[datetime]:
        result = await self.session.execute(
            select(Job.created_at).where(Job.type == type).order_by(Job.created_at.desc()).limit(1)
        )
        return result.scalar_one_or_none()

    async def delete_finished_before(self, cutoff: datetime) -> int:
        """Purge ``succeeded`` and ``dead`` jobs last touched before ``cutoff``."""
        result = await self.session.execute(
            delete(Job).where(
                Job.status.in_((job_policy.SUCCEEDED, job_policy.DEAD)),
                Job.updated_at < cutoff,
            )
        )
        return result.rowcount  # type: ignore[attr-defined,no-any-return]
