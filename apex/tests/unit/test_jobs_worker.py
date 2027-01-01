from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from apex.jobs import worker
from apex.jobs.registry import PeriodicJob, build_handlers, due_periodic_types, validate_periodic

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def test_due_periodic_types():
    table = [PeriodicJob("a", timedelta(hours=1)), PeriodicJob("b", timedelta(hours=1)),
             PeriodicJob("c", timedelta(hours=1))]
    last = {"a": None, "b": NOW - timedelta(minutes=10), "c": NOW - timedelta(hours=2)}
    assert due_periodic_types(table, last, NOW) == ["a", "c"]


def test_validate_periodic_requires_handler():
    handlers = build_handlers(a=AsyncMock())
    validate_periodic([PeriodicJob("a", timedelta(1))], handlers)
    with pytest.raises(ValueError):
        validate_periodic([PeriodicJob("x", timedelta(1))], handlers)


def test_heartbeat_age(tmp_path: Path):
    p = tmp_path / "hb"
    assert worker.heartbeat_age(p) == float("inf")
    worker.beat(p)
    assert worker.heartbeat_age(p) < 5


def _session_factory():
    session = MagicMock()
    session.commit = AsyncMock()
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=session)
    cm.__aexit__ = AsyncMock(return_value=False)
    return MagicMock(return_value=cm)


async def _run(handler, job):
    repo = MagicMock()
    repo.claim = AsyncMock(return_value=job)
    repo.get = AsyncMock(return_value=job)
    repo.complete = AsyncMock()
    repo.fail = AsyncMock()
    with patch.object(worker, "JobRepository", return_value=repo):
        done = await worker.run_one(
            worker_id="w", handlers={"t": handler}, session_factory=_session_factory(),
            settings=None, runtime_factory=MagicMock(),
        )
    return done, repo


def _job():
    return SimpleNamespace(id="1", type="t", payload={"k": 1}, attempts=2,
                           status="running", locked_by="w")


async def test_dispatch_success_completes():
    handler = AsyncMock()
    done, repo = await _run(handler, _job())
    assert done
    payload, ctx = handler.call_args.args
    assert payload == {"k": 1} and ctx.attempt == 2
    repo.complete.assert_awaited_once()
    repo.fail.assert_not_awaited()


async def test_dispatch_failure_fails_job():
    done, repo = await _run(AsyncMock(side_effect=RuntimeError("boom")), _job())
    assert done
    repo.fail.assert_awaited_once()
    assert "boom" in repo.fail.call_args.args[1]
    repo.complete.assert_not_awaited()


async def test_no_job_returns_false():
    done, _ = await _run(AsyncMock(), None)
    assert done is False


async def test_enqueue_periodic_enqueues_only_due():
    repo = MagicMock()
    repo.last_created_at = AsyncMock(side_effect=[None, NOW])
    repo.enqueue = AsyncMock()
    table = [PeriodicJob("a", timedelta(hours=1)), PeriodicJob("b", timedelta(hours=1))]
    with patch.object(worker, "JobRepository", return_value=repo):
        due = await worker.enqueue_periodic(MagicMock(), table, NOW)
    assert due == ["a"]
    repo.enqueue.assert_awaited_once_with("a", {}, dedupe_key="periodic:a")


@pytest.mark.asyncio
async def test_heartbeat_beats_while_job_runs(tmp_path: Path):
    import asyncio

    hb = tmp_path / "hb"
    beats: list[int] = []
    seen: list[int] = []
    real_beat = worker.beat

    def counting_beat(path: Path = hb) -> None:
        real_beat(path)
        beats.append(1)

    async def slow(payload, ctx):
        await asyncio.sleep(0)
        start = len(beats)
        for _ in range(500):
            if len(beats) >= start + 2:
                break
            await asyncio.sleep(0.01)
        seen.append(len(beats) - start)

    repo = MagicMock()
    job = _job()
    repo.claim = AsyncMock(return_value=job)
    repo.get = AsyncMock(return_value=job)
    repo.complete = AsyncMock()
    with patch.object(worker, "JobRepository", return_value=repo), \
            patch.object(worker, "beat", counting_beat):
        await worker.run_one(
            worker_id="w", handlers={"t": slow}, session_factory=_session_factory(),
            settings=None, runtime_factory=MagicMock(),
            heartbeat_path=hb, heartbeat_interval=0.02,
        )
    assert seen and seen[0] >= 2
    assert hb.exists()


@pytest.mark.asyncio
async def test_lease_is_renewed_during_a_long_job():
    import asyncio

    async def slow(payload, ctx):
        await asyncio.sleep(0.35)

    repo = MagicMock()
    job = _job()
    repo.claim = AsyncMock(return_value=job)
    repo.get = AsyncMock(return_value=job)
    repo.complete = AsyncMock()
    repo.extend_lease = AsyncMock(return_value=True)
    with patch.object(worker, "JobRepository", return_value=repo):
        await worker.run_one(
            worker_id="w", handlers={"t": slow}, session_factory=_session_factory(),
            settings=None, runtime_factory=MagicMock(), lease_seconds=0.3,  # type: ignore[arg-type]
        )
    assert repo.extend_lease.await_count >= 2
    assert repo.extend_lease.await_args.args == ("1", "w", 0.3)
    repo.complete.assert_awaited_once()


@pytest.mark.asyncio
async def test_lost_lease_is_logged(caplog):
    import asyncio

    renewal = asyncio.create_task(worker.renew_lease_while_running(AsyncMock(return_value=False), 0.01, "j1"))
    await asyncio.sleep(0.05)
    renewal.cancel()
    assert "lost its lease" in caplog.text


def test_main_is_not_duplicated_in_jobs_worker():
    assert not hasattr(worker, "main")
