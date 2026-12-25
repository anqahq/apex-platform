"""Pure decision logic for the durable job queue (no I/O, no database)."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

QUEUED = "queued"
RUNNING = "running"
SUCCEEDED = "succeeded"
FAILED = "failed"
DEAD = "dead"
JOB_STATUSES = (QUEUED, RUNNING, SUCCEEDED, FAILED, DEAD)
ACTIVE_STATUSES = (QUEUED, RUNNING)

BACKOFF_BASE_SECONDS = 30
BACKOFF_CAP_SECONDS = 3600


@dataclass(frozen=True)
class FailDecision:
    status: str
    run_after: Optional[datetime]


def backoff_delay_seconds(
    attempts: int,
    base: int = BACKOFF_BASE_SECONDS,
    cap: int = BACKOFF_CAP_SECONDS,
) -> int:
    """Exponential delay after ``attempts`` failed attempts (1 -> base, 2 -> 2*base, ...)."""
    exponent = max(attempts, 1) - 1
    return min(base * (2**exponent), cap)


def decide_failure(attempts: int, max_attempts: int, now: datetime) -> FailDecision:
    """Retry with backoff while attempts remain, otherwise the job is dead."""
    if attempts >= max_attempts:
        return FailDecision(status=DEAD, run_after=None)
    return FailDecision(
        status=QUEUED, run_after=now + timedelta(seconds=backoff_delay_seconds(attempts))
    )


def lease_expired(status: str, locked_until: Optional[datetime], now: datetime) -> bool:
    return status == RUNNING and locked_until is not None and locked_until < now
