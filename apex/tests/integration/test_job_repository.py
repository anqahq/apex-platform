"""JobRepository against Postgres: claiming, retry backoff, lease reclaim, dedupe."""

import asyncio
import os
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import delete

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)

TYPE = "test.job"


@pytest_asyncio.fixture(autouse=True)
async def _clean():
    from apex.core.database import AsyncSessionLocal, engine
    from apex.models.job import Job

    async def wipe():
        async with AsyncSessionLocal() as s:
            await s.execute(delete(Job).where(Job.type == TYPE))
            await s.commit()

    await wipe()
    yield
    await wipe()
    await engine.dispose()


async def _enqueue(n=1, **kw):
    from apex.core.database import AsyncSessionLocal
    from apex.repositories.job_repository import JobRepository

    async with AsyncSessionLocal() as s:
        repo = JobRepository(s)
        ids = [(await repo.enqueue(TYPE, {"n": i}, **kw)).id for i in range(n)]
        await s.commit()
    return ids


async def _claim(worker, lease=60, now=None):
    from apex.core.database import AsyncSessionLocal
    from apex.repositories.job_repository import JobRepository

    async with AsyncSessionLocal() as s:
        job = await JobRepository(s).claim(worker, [TYPE], lease, now=now)
        await s.commit()
        return job.id if job else None


async def _get(job_id):
    from apex.core.database import AsyncSessionLocal
    from apex.models.job import Job

    async with AsyncSessionLocal() as s:
        return await s.get(Job, job_id)


@pytest.mark.asyncio
async def test_concurrent_claimers_never_share_a_job():
    ids = await _enqueue(5)
    claimed = await asyncio.gather(*[_claim(f"w{i}") for i in range(10)])
    got = [c for c in claimed if c is not None]
    assert len(got) == 5
    assert sorted(got) == sorted(ids)


@pytest.mark.asyncio
async def test_failed_job_is_retried_after_backoff():
    from apex.core.database import AsyncSessionLocal
    from apex.repositories.job_repository import JobRepository

    (job_id,) = await _enqueue()
    now = datetime.now(timezone.utc)
    assert await _claim("w1", now=now) == job_id
    async with AsyncSessionLocal() as s:
        repo = JobRepository(s)
        await repo.fail(await repo.get(job_id), "boom", now=now)
        await s.commit()
    job = await _get(job_id)
    assert job.status == "queued" and job.last_error == "boom" and job.attempts == 1
    assert await _claim("w2", now=now) is None
    assert await _claim("w2", now=now + timedelta(seconds=31)) == job_id
    assert (await _get(job_id)).attempts == 2


@pytest.mark.asyncio
async def test_job_is_dead_after_max_attempts():
    from apex.core.database import AsyncSessionLocal
    from apex.repositories.job_repository import JobRepository

    (job_id,) = await _enqueue(max_attempts=1)
    await _claim("w1")
    async with AsyncSessionLocal() as s:
        repo = JobRepository(s)
        await repo.fail(await repo.get(job_id), "boom")
        await s.commit()
    assert (await _get(job_id)).status == "dead"


@pytest.mark.asyncio
async def test_expired_lease_is_reclaimed():
    from apex.core.database import AsyncSessionLocal
    from apex.repositories.job_repository import JobRepository

    (job_id,) = await _enqueue()
    now = datetime.now(timezone.utc)
    assert await _claim("w1", lease=10, now=now) == job_id
    later = now + timedelta(seconds=11)
    async with AsyncSessionLocal() as s:
        repo = JobRepository(s)
        assert await repo.release_expired_leases(now=now) == 0
        assert await repo.release_expired_leases(now=later) == 1
        await s.commit()
    job = await _get(job_id)
    assert job.status == "queued" and job.locked_by is None
    assert await _claim("w2", now=later + timedelta(seconds=31)) == job_id


@pytest.mark.asyncio
async def test_dedupe_key_returns_existing_active_job():
    from apex.core.database import AsyncSessionLocal
    from apex.repositories.job_repository import JobRepository

    async with AsyncSessionLocal() as s:
        repo = JobRepository(s)
        a = await repo.enqueue(TYPE, dedupe_key="k")
        b = await repo.enqueue(TYPE, dedupe_key="k")
        await s.commit()
        assert a.id == b.id
    await _claim("w1")
    async with AsyncSessionLocal() as s:
        repo = JobRepository(s)
        job = await repo.get(a.id)
        await repo.complete(job)
        c = await repo.enqueue(TYPE, dedupe_key="k")
        await s.commit()
        assert c.id != a.id


@pytest.mark.asyncio
async def test_enqueue_rolls_back_with_caller_transaction():
    from apex.core.database import AsyncSessionLocal
    from apex.repositories.job_repository import JobRepository

    async with AsyncSessionLocal() as s:
        await JobRepository(s).enqueue(TYPE)
        await s.rollback()
    assert await _claim("w1") is None
