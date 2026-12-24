"""Integration tests: webhook REST endpoints.

Requires DATABASE_URL in environment (skipped otherwise).
"""

import os
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

from tests.integration.api.conftest import register_and_login

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)

_VALID_PAYLOAD = {
    "name": "Test hook",
    "url": "https://example.com/hook",
    "events": ["agent.updated"],
}


@pytest.mark.asyncio
async def test_create_webhook_returns_201_and_secret(client: AsyncClient):
    suffix = uuid.uuid4().hex[:8]
    token = await register_and_login(
        client, f"wh-{suffix}@test.com", "password123", f"WH Org {suffix}"
    )
    headers = {"Authorization": f"Bearer {token}"}

    resp = await client.post("/api/v1/webhooks", json=_VALID_PAYLOAD, headers=headers)
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert "plaintext_secret" in data
    assert data["name"] == "Test hook"
    assert data["enabled"] is True


@pytest.mark.asyncio
async def test_list_webhooks_only_returns_own_org(client: AsyncClient):
    suffix = uuid.uuid4().hex[:8]
    token_a = await register_and_login(
        client, f"wh-a-{suffix}@test.com", "password123", f"WH OrgA {suffix}"
    )
    token_b = await register_and_login(
        client, f"wh-b-{suffix}@test.com", "password123", f"WH OrgB {suffix}"
    )
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    await client.post("/api/v1/webhooks", json=_VALID_PAYLOAD, headers=headers_a)

    resp_b = await client.get("/api/v1/webhooks", headers=headers_b)
    assert resp_b.status_code == 200
    assert resp_b.json() == []


@pytest.mark.asyncio
async def test_get_webhook_cross_org_returns_404(client: AsyncClient):
    suffix = uuid.uuid4().hex[:8]
    token_a = await register_and_login(
        client, f"wh-ca-{suffix}@test.com", "password123", f"WH OrgCA {suffix}"
    )
    token_b = await register_and_login(
        client, f"wh-cb-{suffix}@test.com", "password123", f"WH OrgCB {suffix}"
    )
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    create_resp = await client.post(
        "/api/v1/webhooks", json=_VALID_PAYLOAD, headers=headers_a
    )
    webhook_id = create_resp.json()["id"]

    resp = await client.get(f"/api/v1/webhooks/{webhook_id}", headers=headers_b)
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_patch_webhook_disable(client: AsyncClient):
    suffix = uuid.uuid4().hex[:8]
    token = await register_and_login(
        client, f"wh-patch-{suffix}@test.com", "password123", f"WH PatchOrg {suffix}"
    )
    headers = {"Authorization": f"Bearer {token}"}

    create_resp = await client.post("/api/v1/webhooks", json=_VALID_PAYLOAD, headers=headers)
    webhook_id = create_resp.json()["id"]

    resp = await client.patch(
        f"/api/v1/webhooks/{webhook_id}", json={"enabled": False}, headers=headers
    )
    assert resp.status_code == 200
    assert resp.json()["enabled"] is False


@pytest.mark.asyncio
async def test_delete_webhook(client: AsyncClient):
    suffix = uuid.uuid4().hex[:8]
    token = await register_and_login(
        client, f"wh-del-{suffix}@test.com", "password123", f"WH DelOrg {suffix}"
    )
    headers = {"Authorization": f"Bearer {token}"}

    create_resp = await client.post("/api/v1/webhooks", json=_VALID_PAYLOAD, headers=headers)
    webhook_id = create_resp.json()["id"]

    del_resp = await client.delete(f"/api/v1/webhooks/{webhook_id}", headers=headers)
    assert del_resp.status_code == 204

    get_resp = await client.get(f"/api/v1/webhooks/{webhook_id}", headers=headers)
    assert get_resp.status_code == 404


@pytest.mark.asyncio
async def test_list_deliveries_returns_only_own_webhook(client: AsyncClient):
    suffix = uuid.uuid4().hex[:8]
    token = await register_and_login(
        client, f"wh-dlv-{suffix}@test.com", "password123", f"WH DlvOrg {suffix}"
    )
    headers = {"Authorization": f"Bearer {token}"}

    create_resp = await client.post("/api/v1/webhooks", json=_VALID_PAYLOAD, headers=headers)
    webhook_id = create_resp.json()["id"]

    resp = await client.get(f"/api/v1/webhooks/{webhook_id}/deliveries", headers=headers)
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


@pytest.mark.asyncio
async def test_test_endpoint_returns_delivery_result(client: AsyncClient):
    suffix = uuid.uuid4().hex[:8]
    token = await register_and_login(
        client, f"wh-tst-{suffix}@test.com", "password123", f"WH TstOrg {suffix}"
    )
    headers = {"Authorization": f"Bearer {token}"}

    create_resp = await client.post("/api/v1/webhooks", json=_VALID_PAYLOAD, headers=headers)
    webhook_id = create_resp.json()["id"]

    mock_resp = MagicMock()
    mock_resp.is_success = True
    mock_resp.status_code = 200
    mock_resp.text = "ok"

    with patch("apex.api.v1.routes.webhooks.httpx.AsyncClient") as mock_cls:
        mock_http = AsyncMock()
        mock_http.__aenter__.return_value = mock_http
        mock_http.__aexit__.return_value = None
        mock_http.post.return_value = mock_resp
        mock_cls.return_value = mock_http

        resp = await client.post(f"/api/v1/webhooks/{webhook_id}/test", headers=headers)

    assert resp.status_code == 200
    data = resp.json()
    assert data["status_code"] == 200
    assert "latency_ms" in data
    assert data["delivered"] is True


@pytest.mark.asyncio
async def test_create_webhook_invalid_event_returns_422(client: AsyncClient):
    suffix = uuid.uuid4().hex[:8]
    token = await register_and_login(
        client, f"wh-inv-{suffix}@test.com", "password123", f"WH InvOrg {suffix}"
    )
    headers = {"Authorization": f"Bearer {token}"}

    resp = await client.post(
        "/api/v1/webhooks",
        json={"name": "Bad hook", "url": "https://example.com/hook", "events": ["not.a.real.event"]},
        headers=headers,
    )
    assert resp.status_code == 422
