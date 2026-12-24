"""Redis-backed job queues for evaluation runs and webhook deliveries."""

from __future__ import annotations

import logging
from uuid import UUID

from redis.asyncio import Redis

logger = logging.getLogger(__name__)

# Redis list key for evaluation run jobs (payload: run_id as string)
EVAL_QUEUE_KEY = "apex:evaluation:queue"


async def enqueue_evaluation_run(redis: Redis, run_id: UUID) -> None:
    """Push an evaluation run onto the queue. Worker will process it via BLPOP."""
    if redis is None:
        raise ValueError("Redis client is required to enqueue evaluation jobs")
    key = EVAL_QUEUE_KEY
    await redis.rpush(key, str(run_id))  # type: ignore[misc]
    logger.info("Enqueued evaluation run %s", run_id)


async def dequeue_evaluation_job(
    redis: Redis,
    timeout_seconds: int = 30,
) -> UUID | None:
    """
    Block until a job is available or timeout. Returns run_id or None on timeout.
    Uses BLPOP so only one worker consumes each job.
    """
    if redis is None:
        return None
    result = await redis.blpop([EVAL_QUEUE_KEY], timeout=timeout_seconds)  # type: ignore[misc]
    if result is None:
        return None
    # result is (key, value) e.g. (b'apex:evaluation:queue', b'...uuid...')
    _, value = result
    raw = value.decode("utf-8") if isinstance(value, bytes) else value
    try:
        return UUID(raw)
    except (ValueError, TypeError):
        logger.warning("Invalid run_id in queue: %s", raw)
        return None


# ── Webhook delivery queue ────────────────────────────────────────────────────

WEBHOOK_DELIVERY_QUEUE_KEY = "apex:webhook:delivery:queue"


async def enqueue_webhook_delivery(redis: Redis, delivery_id: UUID) -> None:
    """Push a webhook delivery ID onto the queue. Worker processes it via BLPOP."""
    if redis is None:
        return
    await redis.rpush(WEBHOOK_DELIVERY_QUEUE_KEY, str(delivery_id))  # type: ignore[misc]
    logger.debug("Enqueued webhook delivery %s", delivery_id)


async def dequeue_webhook_delivery(
    redis: Redis,
    timeout_seconds: int = 5,
) -> UUID | None:
    """Block until a delivery job is available or timeout. Returns delivery_id or None."""
    if redis is None:
        return None
    result = await redis.blpop([WEBHOOK_DELIVERY_QUEUE_KEY], timeout=timeout_seconds)  # type: ignore[misc]
    if result is None:
        return None
    _, value = result
    raw = value.decode("utf-8") if isinstance(value, bytes) else value
    try:
        return UUID(raw)
    except (ValueError, TypeError):
        logger.warning("Invalid delivery_id in queue: %s", raw)
        return None
