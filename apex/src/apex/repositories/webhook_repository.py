"""Repositories for Webhook and WebhookDelivery."""

from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import and_, cast, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from apex.models.webhook import Webhook, WebhookDelivery
from apex.repositories.base import BaseRepository

RETRY_CLAIM_SECONDS = 300
STALE_PENDING_SECONDS = 600


class WebhookRepository(BaseRepository[Webhook]):

    def __init__(self, session: AsyncSession):
        super().__init__(Webhook, session)

    async def list_by_org(self, org_id: UUID) -> list[Webhook]:
        result = await self.session.execute(
            select(Webhook)
            .where(Webhook.organization_id == org_id)
            .order_by(Webhook.created_at.desc())
        )
        return list(result.scalars().all())

    async def list_enabled_for_event(self, org_id: UUID, event: str) -> list[Webhook]:
        """Return enabled webhooks subscribed to this event (JSONB containment)."""
        result = await self.session.execute(
            select(Webhook).where(
                Webhook.organization_id == org_id,
                Webhook.enabled == True,  # noqa: E712
                Webhook.events.cast(JSONB).contains(cast([event], JSONB)),
            )
        )
        return list(result.scalars().all())

    async def touch_last_delivery(self, webhook_id: UUID) -> None:
        row = await self.get(webhook_id)
        if row:
            row.last_delivery_at = datetime.now(timezone.utc)
            await self.session.flush()

    async def touch_last_failure(self, webhook_id: UUID) -> None:
        row = await self.get(webhook_id)
        if row:
            row.last_failure_at = datetime.now(timezone.utc)
            await self.session.flush()

    async def increment_failure(self, webhook_id: UUID) -> None:
        row = await self.get(webhook_id)
        if row:
            row.failure_count += 1
            row.last_failure_at = datetime.now(timezone.utc)
            await self.session.flush()

    async def disable(self, webhook_id: UUID) -> None:
        row = await self.get(webhook_id)
        if row:
            row.enabled = False
            await self.session.flush()


class WebhookDeliveryRepository(BaseRepository[WebhookDelivery]):

    def __init__(self, session: AsyncSession):
        super().__init__(WebhookDelivery, session)

    async def create_delivery(
        self,
        webhook_id: UUID,
        organization_id: UUID,
        event: str,
        payload: dict,
    ) -> WebhookDelivery:
        return await self.create(
            webhook_id=webhook_id,
            organization_id=organization_id,
            event=event,
            payload=payload,
            status="pending",
            attempt_count=0,
        )

    async def list_by_webhook(self, webhook_id: UUID, limit: int = 50) -> list[WebhookDelivery]:
        result = await self.session.execute(
            select(WebhookDelivery)
            .where(WebhookDelivery.webhook_id == webhook_id)
            .order_by(WebhookDelivery.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def mark_delivered(
        self,
        delivery_id: UUID,
        response_code: int,
        response_body: str | None,
    ) -> None:
        row = await self.get(delivery_id)
        if row:
            row.status = "delivered"
            row.response_code = response_code
            row.response_body = (response_body or "")[:4096]
            row.attempt_count += 1
            row.delivered_at = datetime.now(timezone.utc)
            row.next_retry_at = None
            await self.session.flush()

    async def mark_failed(
        self,
        delivery_id: UUID,
        response_code: int | None,
        response_body: str | None,
        next_retry_at: datetime | None,
    ) -> None:
        row = await self.get(delivery_id)
        if row:
            row.status = "failed"
            row.response_code = response_code
            row.response_body = (response_body or "")[:4096]
            row.attempt_count += 1
            row.next_retry_at = next_retry_at
            await self.session.flush()

    async def get_due_retries(
        self, limit: int = 100, claim_seconds: int = RETRY_CLAIM_SECONDS
    ) -> list[WebhookDelivery]:
        """Claim failed deliveries whose retry window has elapsed, and pending ones left
        unsent for a while (e.g. skipped while the webhooks switch was off).

        Rows are locked (FOR UPDATE SKIP LOCKED) and ``next_retry_at`` is pushed
        ``claim_seconds`` ahead in the same transaction, so a second sweep does not
        see them once the caller commits. ``mark_delivered``/``mark_failed`` overwrite it.
        """
        now = datetime.now(timezone.utc)
        failed_due = and_(
            WebhookDelivery.status == "failed",
            WebhookDelivery.next_retry_at != None,  # noqa: E711
            WebhookDelivery.next_retry_at <= now,
        )
        pending_stale = and_(
            WebhookDelivery.status == "pending",
            WebhookDelivery.created_at <= now - timedelta(seconds=STALE_PENDING_SECONDS),
            or_(WebhookDelivery.next_retry_at.is_(None), WebhookDelivery.next_retry_at <= now),
        )
        result = await self.session.execute(
            select(WebhookDelivery)
            .where(or_(failed_due, pending_stale), WebhookDelivery.attempt_count < 3)
            .order_by(WebhookDelivery.created_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        rows = list(result.scalars().all())
        for row in rows:
            row.next_retry_at = now + timedelta(seconds=claim_seconds)
        await self.session.flush()
        return rows
