"""Pure decision logic for the durable job queue (no I/O, no database)."""

import re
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

LAST_ERROR_MAX_CHARS = 2000

_URL_CREDENTIALS = re.compile(r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]*://)[^/\s:@]+(?::[^/\s@]*)?@")
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(?P<name>api[_-]?key|token|secret|password|passwd|authorization)(?P<sep>[\"']?\s*[=:]\s*)"
    r"(?:Bearer\s+)?[^\s,;\"'&]+"
)
_KEY_LIKE = re.compile(r"\b(?:sk|pk|gsk|xox[a-z])-?[A-Za-z0-9_-]{16,}|\bBearer\s+[A-Za-z0-9._~+/=-]{8,}")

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


def sanitize_error(message: str, limit: int = LAST_ERROR_MAX_CHARS) -> str:
    """Redact URL credentials and key-like tokens, then truncate to ``limit`` characters."""
    redacted = _URL_CREDENTIALS.sub(r"\g<scheme>***@", message)
    redacted = _SECRET_ASSIGNMENT.sub(r"\g<name>\g<sep>***", redacted)
    redacted = _KEY_LIKE.sub("***", redacted)
    return redacted if len(redacted) <= limit else redacted[: limit - 3] + "..."
