"""Single wiring of ``WebhookService``: every builder reads the ``webhooks`` switch here."""

from __future__ import annotations

from collections.abc import Set as AbstractSet

from sqlalchemy.ext.asyncio import AsyncSession

from apex.core.config import settings
from apex.jobs.enqueue import webhook_delivery_enqueuer
from apex.repositories.webhook_repository import WebhookDeliveryRepository, WebhookRepository
from apex.services.webhook_service import WebhookService


def build_webhook_service(
    db: AsyncSession, *, features: AbstractSet[str] | None = None
) -> WebhookService:
    active = settings.features if features is None else features
    return WebhookService(
        webhook_repo=WebhookRepository(db),
        delivery_repo=WebhookDeliveryRepository(db),
        enqueue=webhook_delivery_enqueuer(db),
        enabled="webhooks" in active,
    )
