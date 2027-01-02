"""API keys scoped to chat:send or to read scopes get 403 on every agent write and run-start route.

Covers API keys only (no user-role cases here).

Requires DATABASE_URL env var (real Postgres). Skipped otherwise.
"""

from __future__ import annotations

import os
import uuid

import pytest
from httpx import AsyncClient

from tests.integration.api.conftest import create_org_with_agent

pytestmark = [
    pytest.mark.skipif(
        not os.getenv("DATABASE_URL"),
        reason="DATABASE_URL not set — skipping integration tests",
    ),
]

MANIFEST = {"version": 1, "agent": {"name": "a", "instructions": "x"}}


async def _key_headers(client: AsyncClient, admin: dict, scopes: list[str]) -> dict:
    resp = await client.post(
        "/api/v1/api-keys", headers=admin, json={"name": f"k-{uuid.uuid4().hex[:6]}", "scopes": scopes}
    )
    assert resp.status_code == 201, resp.text
    return {"Authorization": f"Bearer {resp.json()['plaintext_key']}"}


@pytest.mark.asyncio
@pytest.mark.parametrize("scopes", [["chat:send"], ["agents:read", "evaluation:read"]])
async def test_keys_without_agent_write_scope_get_403(client: AsyncClient, scopes: list[str]):
    org = await create_org_with_agent(client)
    headers = await _key_headers(client, org.headers, scopes)
    agent = f"/api/v1/agents/{org.agent_id}"
    suite = str(uuid.uuid4())
    calls = [
        ("POST", "/api/v1/agents", {"name": "x", "model_ref_id": org.model_ref_id}),
        ("PUT", agent, {"name": "x"}),
        ("DELETE", agent, None),
        (
            "POST",
            "/api/v1/evaluation/runs",
            {"scope_type": "single", "scope_payload": {}, "judge_config_id": suite},
        ),
        ("PUT", f"{agent}/draft", {"system_message": "x"}),
        ("DELETE", f"{agent}/draft", None),
        ("POST", f"{agent}/draft/ship", None),
        ("POST", f"{agent}/versions/1/restore", None),
        ("POST", "/api/v1/manifest/apply", {"manifest": MANIFEST, "mode": "draft"}),
        ("POST", f"/api/v1/evaluation/test-suites/{suite}/check", {"target": "draft"}),
        ("POST", f"/api/v1/evaluation/test-suites/{suite}/run", {"target": "draft"}),
    ]
    for method, url, body in calls:
        resp = await client.request(method, url, headers=headers, json=body)
        assert resp.status_code == 403, (method, url, resp.status_code, resp.text)


@pytest.mark.asyncio
async def test_write_key_passes_the_permission_check(client: AsyncClient):
    org = await create_org_with_agent(client)
    headers = await _key_headers(client, org.headers, ["agents:write"])

    resp = await client.put(
        f"/api/v1/agents/{org.agent_id}/draft", headers=headers, json={"model_ref_id": org.model_ref_id, "system_message": "x"}
    )

    assert resp.status_code == 200, resp.text


@pytest.mark.asyncio
async def test_patch_test_suite_with_null_is_422(client: AsyncClient):
    org = await create_org_with_agent(client)
    created = await client.post(
        "/api/v1/evaluation/test-suites",
        headers=org.headers,
        json={"name": "s", "agent_id": org.agent_id, "saved_conversation_ids": []},
    )
    assert created.status_code == 201, created.text
    url = f"/api/v1/evaluation/test-suites/{created.json()['id']}"

    for field in ("run_on_change", "name", "saved_conversation_ids"):
        resp = await client.patch(url, headers=org.headers, json={field: None})
        assert resp.status_code == 422, (field, resp.text)
