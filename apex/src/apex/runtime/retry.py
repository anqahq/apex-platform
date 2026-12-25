"""Retry policy shared by every adapter: pure backoff computation."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RetryPolicy:
    """Bounded exponential backoff: ``max_attempts`` counts the first try."""

    max_attempts: int = 3
    initial_delay: float = 0.5
    multiplier: float = 2.0
    max_delay: float = 8.0
    jitter: float = 0.1


def backoff_delay(policy: RetryPolicy, attempt: int, error: BaseException, rand: float) -> float:
    """Delay before retry number ``attempt`` (1-based); honours ``Retry-After`` for 429s.

    ``rand`` in [0, 1) is injected to keep this pure.
    """
    delay = min(policy.initial_delay * policy.multiplier ** (attempt - 1), policy.max_delay)
    delay += delay * policy.jitter * (2 * rand - 1)
    retry_after = getattr(error, "retry_after", None)
    if isinstance(retry_after, int | float):
        delay = max(delay, min(float(retry_after), policy.max_delay))
    return max(0.0, delay)
