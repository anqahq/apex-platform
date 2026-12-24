"""
Webhook delivery worker: consumes jobs from Redis, POSTs to operator URLs, retries.

Run with: python -m apex.webhook_worker

Uses same env as API: DATABASE_URL, REDIS_URL.
"""

from __future__ import annotations

import asyncio
import logging
import signal
import sys

from dotenv import load_dotenv

load_dotenv(override=True)

from redis.asyncio import Redis

from apex.core.config import settings
from apex.core.database import AsyncSessionLocal, close_db
from apex.queue import dequeue_webhook_delivery
from apex.repositories.webhook_repository import WebhookDeliveryRepository, WebhookRepository
from apex.services.webhook_service import WebhookService
from apex.utils.logging import setup_logging

logger = logging.getLogger(__name__)

_shutdown = False


def _handle_signal(_signum, _frame):
    global _shutdown
    _shutdown = True
    logger.info("Shutdown requested, finishing current job then exiting")


async def _run_retries(redis: Redis) -> None:
    """Pick up any failed deliveries whose retry window has elapsed."""
    async with AsyncSessionLocal() as session:
        try:
            svc = WebhookService(
                webhook_repo=WebhookRepository(session),
                delivery_repo=WebhookDeliveryRepository(session),
                redis=redis,
            )
            due = await svc.delivery_repo.get_due_retries(limit=50)
            if due:
                logger.info("Retrying %s webhook deliveries", len(due))
            for delivery in due:
                await svc.deliver(delivery.id)
            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception("Retry sweep failed")


async def run_worker_loop(redis: Redis) -> None:
    """Consume delivery jobs and run retry sweeps until shutdown."""
    global _shutdown
    while not _shutdown:
        delivery_id = await dequeue_webhook_delivery(redis, timeout_seconds=5)

        if delivery_id is not None:
            logger.info("Processing webhook delivery %s", delivery_id)
            async with AsyncSessionLocal() as session:
                try:
                    svc = WebhookService(
                        webhook_repo=WebhookRepository(session),
                        delivery_repo=WebhookDeliveryRepository(session),
                        redis=redis,
                    )
                    await svc.deliver(delivery_id)
                    await session.commit()
                except Exception:
                    await session.rollback()
                    logger.exception("Unhandled error delivering %s", delivery_id)

        # Retry sweep runs every loop iteration (timeout=5s cadence).
        await _run_retries(redis)


async def main() -> None:
    """Connect to Redis and run the worker loop."""
    setup_logging(debug=settings.debug, log_level=settings.log_level)
    logger.info(
        "Webhook worker starting (redis=%s)",
        settings.redis_url.split("@")[-1] if "@" in settings.redis_url else "local",
    )

    try:
        redis = Redis.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
        )
    except Exception as e:
        logger.error("Failed to connect to Redis: %s", e, exc_info=True)
        sys.exit(1)

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    try:
        await run_worker_loop(redis)
    finally:
        await redis.aclose()
        await close_db()
        logger.info("Webhook worker stopped")


if __name__ == "__main__":
    asyncio.run(main())
