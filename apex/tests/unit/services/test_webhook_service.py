"""Unit tests for WebhookService (httpx mocked)."""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from apex.core.security import encrypt_secret, generate_webhook_secret
from apex.services.webhook_service import WebhookService


# ── Fake model helpers ──────────────────────────────────────────────────────

def _make_webhook(*, enabled=True, failure_count=0):
    w = MagicMock()
    w.id = uuid4()
    w.organization_id = uuid4()
    w.name = "Test hook"
    w.url = "https://example.com/hook"
    w.secret_encrypted = encrypt_secret(generate_webhook_secret())
    w.enabled = enabled
    w.failure_count = failure_count
    return w


def _make_delivery(*, webhook_id=None, attempt_count=0):
    d = MagicMock()
    d.id = uuid4()
    d.webhook_id = webhook_id or uuid4()
    d.organization_id = uuid4()
    d.event = "agent.updated"
    d.payload = {"id": str(uuid4()), "event": "agent.updated", "data": {}}
    d.status = "pending"
    d.attempt_count = attempt_count
    return d


def _make_svc(webhook, delivery):
    webhook_repo = AsyncMock()
    delivery_repo = AsyncMock()
    webhook_repo.get.return_value = webhook
    delivery_repo.get.return_value = delivery
    svc = WebhookService(webhook_repo=webhook_repo, delivery_repo=delivery_repo, redis=None)
    return svc, webhook_repo, delivery_repo


# ── deliver: success path ───────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_deliver_success_marks_delivered():
    webhook = _make_webhook()
    delivery = _make_delivery(webhook_id=webhook.id)
    svc, webhook_repo, delivery_repo = _make_svc(webhook, delivery)

    mock_resp = MagicMock()
    mock_resp.is_success = True
    mock_resp.status_code = 200
    mock_resp.text = "ok"

    with patch("apex.services.webhook_service.httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.__aexit__.return_value = None
        mock_client.post.return_value = mock_resp
        mock_client_cls.return_value = mock_client

        await svc.deliver(delivery.id)

    delivery_repo.mark_delivered.assert_awaited_once_with(delivery.id, 200, "ok")
    webhook_repo.touch_last_delivery.assert_awaited_once_with(webhook.id)
    delivery_repo.mark_failed.assert_not_awaited()


# ── deliver: 4xx failure path ────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_deliver_4xx_schedules_retry():
    webhook = _make_webhook()
    delivery = _make_delivery(webhook_id=webhook.id, attempt_count=0)
    svc, webhook_repo, delivery_repo = _make_svc(webhook, delivery)

    mock_resp = MagicMock()
    mock_resp.is_success = False
    mock_resp.status_code = 422
    mock_resp.text = "unprocessable"

    with patch("apex.services.webhook_service.httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.__aexit__.return_value = None
        mock_client.post.return_value = mock_resp
        mock_client_cls.return_value = mock_client

        await svc.deliver(delivery.id)

    delivery_repo.mark_failed.assert_awaited_once()
    call_kwargs = delivery_repo.mark_failed.call_args
    next_retry = call_kwargs.args[3] if len(call_kwargs.args) > 3 else call_kwargs.kwargs.get("next_retry_at")
    assert next_retry is not None, "next_retry_at should be set after first failure"
    delivery_repo.mark_delivered.assert_not_awaited()


# ── deliver: 3rd failure auto-disables webhook ──────────────────────────────

@pytest.mark.asyncio
async def test_deliver_third_failure_disables_webhook():
    webhook = _make_webhook(failure_count=2)
    delivery = _make_delivery(webhook_id=webhook.id, attempt_count=2)

    webhook_repo = AsyncMock()
    delivery_repo = AsyncMock()
    webhook_repo.get.return_value = webhook
    delivery_repo.get.return_value = delivery
    # list_enabled_for_event returns empty so the recursive fire_event fires nothing
    webhook_repo.list_enabled_for_event.return_value = []

    fresh_webhook = _make_webhook(failure_count=3)
    fresh_webhook.id = webhook.id
    fresh_webhook.organization_id = webhook.organization_id
    # Second call to get (inside _handle_failure fresh check) returns updated count
    webhook_repo.get.side_effect = [webhook, fresh_webhook]

    svc = WebhookService(webhook_repo=webhook_repo, delivery_repo=delivery_repo, redis=None)

    mock_resp = MagicMock()
    mock_resp.is_success = False
    mock_resp.status_code = 500
    mock_resp.text = "server error"

    with patch("apex.services.webhook_service.httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.__aexit__.return_value = None
        mock_client.post.return_value = mock_resp
        mock_client_cls.return_value = mock_client

        await svc.deliver(delivery.id)

    webhook_repo.disable.assert_awaited_once_with(webhook.id)
    delivery_repo.mark_failed.assert_awaited_once()
    # next_retry_at must be None after exhausting attempts
    call_kwargs = delivery_repo.mark_failed.call_args
    next_retry = call_kwargs.args[3] if len(call_kwargs.args) > 3 else call_kwargs.kwargs.get("next_retry_at")
    assert next_retry is None


# ── fire_event with no subscribed webhooks ───────────────────────────────────

@pytest.mark.asyncio
async def test_fire_event_no_subscribers_creates_no_deliveries():
    webhook_repo = AsyncMock()
    delivery_repo = AsyncMock()
    webhook_repo.list_enabled_for_event.return_value = []

    svc = WebhookService(webhook_repo=webhook_repo, delivery_repo=delivery_repo, redis=None)
    await svc.fire_event(uuid4(), "agent.updated", {"agent_id": str(uuid4())})

    delivery_repo.create_delivery.assert_not_awaited()


# ── fire_event with subscribers enqueues deliveries ─────────────────────────

@pytest.mark.asyncio
async def test_fire_event_with_subscriber_creates_delivery():
    webhook = _make_webhook()
    delivery = _make_delivery(webhook_id=webhook.id)

    webhook_repo = AsyncMock()
    delivery_repo = AsyncMock()
    webhook_repo.list_enabled_for_event.return_value = [webhook]
    delivery_repo.create_delivery.return_value = delivery
    delivery_repo.get.return_value = delivery
    webhook_repo.get.return_value = webhook

    # Simulate inline delivery (no redis) — mock the httpx call so it succeeds
    mock_resp = MagicMock()
    mock_resp.is_success = True
    mock_resp.status_code = 200
    mock_resp.text = "ok"

    with patch("apex.services.webhook_service.httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.__aexit__.return_value = None
        mock_client.post.return_value = mock_resp
        mock_client_cls.return_value = mock_client

        svc = WebhookService(webhook_repo=webhook_repo, delivery_repo=delivery_repo, redis=None)
        await svc.fire_event(webhook.organization_id, "agent.updated", {"agent_id": str(uuid4())})

    delivery_repo.create_delivery.assert_awaited_once()
