"""WebhookService: fire events and deliver signed HTTP payloads to operator URLs."""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import httpx

from apex.core.security import decrypt_secret, sign_webhook_payload
from apex.models.webhook import Webhook, WebhookDelivery
from apex.repositories.webhook_repository import WebhookDeliveryRepository, WebhookRepository

logger = logging.getLogger(__name__)

# Exponential backoff delays for retry attempts (seconds): 1 min, 5 min, 30 min
_RETRY_BACKOFF = [60, 300, 1800]
_MAX_ATTEMPTS = 3
_DELIVERY_TIMEOUT = 10.0  # seconds


class WebhookService:

    def __init__(
        self,
        webhook_repo: WebhookRepository,
        delivery_repo: WebhookDeliveryRepository,
        enqueue: Callable[[UUID], Awaitable[None]] | None = None,
        *,
        enabled: bool,
    ) -> None:
        self.enabled = enabled
        self.webhook_repo = webhook_repo
        self.delivery_repo = delivery_repo
        self.enqueue = enqueue

    # ── Public API ────────────────────────────────────────────────────────────

    async def fire_event(
        self,
        org_id: UUID,
        event: str,
        data: dict,
    ) -> None:
        """Enqueue a signed delivery for every enabled webhook subscribed to this event.

        Failures are logged and swallowed — callers must never be blocked by webhook state.
        """
        if not self.enabled:
            return
        try:
            await self._fire_event(org_id, event, data)
        except Exception:
            logger.exception("fire_event failed for org=%s event=%s", org_id, event)

    async def deliver(self, delivery_id: UUID) -> None:
        """Fetch a delivery record, POST to the webhook URL, and update status.

        Called by the webhook worker for both initial deliveries and retries.
        """
        if not self.enabled:
            logger.info("webhooks disabled — leaving delivery %s pending", delivery_id)
            return
        try:
            await self._deliver(delivery_id)
        except Exception:
            logger.exception("deliver failed for delivery_id=%s", delivery_id)

    # ── Internal ──────────────────────────────────────────────────────────────

    async def _fire_event(self, org_id: UUID, event: str, data: dict) -> None:
        webhooks = await self.webhook_repo.list_enabled_for_event(org_id, event)
        if not webhooks:
            return

        envelope = {
            "id": str(uuid4()),
            "event": event,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": data,
        }

        for webhook in webhooks:
            delivery = await self.delivery_repo.create_delivery(
                webhook_id=webhook.id,
                organization_id=org_id,
                event=event,
                payload=envelope,
            )
            if self.enqueue is not None:
                await self.enqueue(delivery.id)
            else:
                # No enqueuer in test/dev context — deliver inline (blocking).
                await self._deliver(delivery.id)

    async def _deliver(self, delivery_id: UUID) -> None:
        delivery = await self.delivery_repo.get(delivery_id)
        if not delivery:
            logger.warning("delivery %s not found", delivery_id)
            return

        webhook = await self.webhook_repo.get(delivery.webhook_id)
        if not webhook or not webhook.enabled:
            logger.info("skipping delivery %s — webhook disabled or deleted", delivery_id)
            return

        secret = decrypt_secret(webhook.secret_encrypted)
        payload_bytes = json.dumps(delivery.payload, default=str).encode()
        signature = sign_webhook_payload(payload_bytes, secret)

        headers = {
            "Content-Type": "application/json",
            "X-Apex-Signature": signature,
            "X-Apex-Event": delivery.event,
            "X-Apex-Delivery": str(delivery.id),
            "User-Agent": "Apex-Webhooks/1.0",
        }

        try:
            async with httpx.AsyncClient(timeout=_DELIVERY_TIMEOUT) as client:
                resp = await client.post(
                    str(webhook.url), content=payload_bytes, headers=headers
                )
            body = resp.text[:4096]
            if resp.is_success:
                await self.delivery_repo.mark_delivered(delivery.id, resp.status_code, body)
                await self.webhook_repo.touch_last_delivery(webhook.id)
                logger.info(
                    "delivered %s event=%s status=%s",
                    delivery_id, delivery.event, resp.status_code,
                )
            else:
                logger.warning(
                    "delivery %s got %s — scheduling retry", delivery_id, resp.status_code
                )
                await self._handle_failure(delivery, webhook, resp.status_code, body)

        except Exception as exc:
            logger.warning("delivery %s raised %s — scheduling retry", delivery_id, exc)
            await self._handle_failure(delivery, webhook, None, str(exc)[:4096])

    async def _handle_failure(
        self,
        delivery: WebhookDelivery,
        webhook: Webhook,
        status_code: int | None,
        body: str,
    ) -> None:
        attempt = delivery.attempt_count + 1  # after this failure

        if attempt < _MAX_ATTEMPTS:
            delay = _RETRY_BACKOFF[attempt - 1]
            next_retry = datetime.now(timezone.utc) + timedelta(seconds=delay)
            await self.delivery_repo.mark_failed(delivery.id, status_code, body, next_retry)
        else:
            # Attempts exhausted — no more retries.
            await self.delivery_repo.mark_failed(delivery.id, status_code, body, None)
            await self.webhook_repo.increment_failure(webhook.id)

            # Auto-disable after 3 accumulated webhook failures.
            fresh = await self.webhook_repo.get(webhook.id)
            if fresh and fresh.failure_count >= 3:
                await self.webhook_repo.disable(webhook.id)
                logger.warning(
                    "webhook %s disabled after %s failures", webhook.id, fresh.failure_count
                )
                # Notify any remaining active webhooks in the org.
                await self._fire_event(
                    webhook.organization_id,
                    "webhook.delivery_failed",
                    {
                        "webhook_id": str(webhook.id),
                        "name": webhook.name,
                        "url": str(webhook.url),
                        "failure_count": fresh.failure_count,
                    },
                )

        await self.webhook_repo.touch_last_failure(webhook.id)
