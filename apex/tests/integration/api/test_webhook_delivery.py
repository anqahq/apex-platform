"""Integration tests: end-to-end webhook delivery and retry poller.

Requires DATABASE_URL in environment (skipped otherwise).
"""

import os
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.api.conftest import register_and_login

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)


async def _get_db_session():
    from apex.core.database import AsyncSessionLocal
    return AsyncSessionLocal()


@pytest.mark.asyncio
async def test_fire_event_creates_delivered_record(client: AsyncClient):
    """Create a webhook, fire an event via WebhookService, assert delivery = delivered."""
    suffix = uuid.uuid4().hex[:8]
    token = await register_and_login(
        client, f"wh-e2e-{suffix}@test.com", "password123", f"WH E2E Org {suffix}"
    )
    headers = {"Authorization": f"Bearer {token}"}

    # Create a webhook subscribed to agent.updated
    create_resp = await client.post(
        "/api/v1/webhooks",
        json={"name": "E2E hook", "url": "https://example.com/e2e", "events": ["agent.updated"]},
        headers=headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    webhook_data = create_resp.json()
    webhook_id = webhook_data["id"]

    # Extract org_id from the JWT to fire the event
    from apex.core.security import decode_access_token
    token_data = decode_access_token(token)
    assert token_data is not None
    org_id = uuid.UUID(token_data.org_id)

    mock_resp = MagicMock()
    mock_resp.is_success = True
    mock_resp.status_code = 200
    mock_resp.text = "accepted"

    async with await _get_db_session() as session:
        from apex.repositories.webhook_repository import WebhookRepository, WebhookDeliveryRepository
        from apex.services.webhook_service import WebhookService

        webhook_repo = WebhookRepository(session)
        delivery_repo = WebhookDeliveryRepository(session)
        svc = WebhookService(webhook_repo=webhook_repo, delivery_repo=delivery_repo, redis=None)

        with patch("apex.services.webhook_service.httpx.AsyncClient") as mock_cls:
            mock_http = AsyncMock()
            mock_http.__aenter__.return_value = mock_http
            mock_http.__aexit__.return_value = None
            mock_http.post.return_value = mock_resp
            mock_cls.return_value = mock_http

            await svc.fire_event(org_id, "agent.updated", {"agent_id": str(uuid.uuid4())})

        # Verify a delivered record exists for this webhook
        deliveries = await delivery_repo.list_by_webhook(uuid.UUID(webhook_id))
        await session.commit()

    assert len(deliveries) == 1
    assert deliveries[0].status == "delivered"
    assert deliveries[0].response_code == 200


@pytest.mark.asyncio
async def test_retry_poller_returns_due_deliveries(client: AsyncClient):
    """Insert a failed delivery with next_retry_at in the past; get_due_retries returns it."""
    suffix = uuid.uuid4().hex[:8]
    token = await register_and_login(
        client, f"wh-retry-{suffix}@test.com", "password123", f"WH Retry Org {suffix}"
    )
    headers = {"Authorization": f"Bearer {token}"}

    from apex.core.security import decode_access_token
    token_data = decode_access_token(token)
    assert token_data is not None
    org_id = uuid.UUID(token_data.org_id)

    # Create a webhook
    create_resp = await client.post(
        "/api/v1/webhooks",
        json={"name": "Retry hook", "url": "https://example.com/retry", "events": ["agent.updated"]},
        headers=headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    webhook_id = uuid.UUID(create_resp.json()["id"])

    async with await _get_db_session() as session:
        from apex.repositories.webhook_repository import WebhookRepository, WebhookDeliveryRepository

        delivery_repo = WebhookDeliveryRepository(session)

        # Create a delivery directly in failed state with an elapsed next_retry_at
        delivery = await delivery_repo.create_delivery(
            webhook_id=webhook_id,
            organization_id=org_id,
            event="agent.updated",
            payload={"id": str(uuid.uuid4()), "event": "agent.updated", "data": {}},
        )
        past = datetime.now(timezone.utc) - timedelta(minutes=5)
        await delivery_repo.mark_failed(delivery.id, 503, "service unavailable", past)
        await session.commit()

    # Verify poller returns this delivery
    async with await _get_db_session() as session:
        from apex.repositories.webhook_repository import WebhookDeliveryRepository
        delivery_repo = WebhookDeliveryRepository(session)
        due = await delivery_repo.get_due_retries(limit=100)

    assert any(str(d.id) == str(delivery.id) for d in due)
