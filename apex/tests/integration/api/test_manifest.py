"""Integration tests for POST /manifest/apply and GET /agents/{id}/manifest.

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

SUITE = {
    "name": "smoke",
    "run_on_change": True,
    "cases": [
        {"name": "leave", "turns": ["How many days?", "And sick days?"], "reference": "25"},
        {"name": "hours", "turns": ["When are you open?"]},
    ],
}


async def _model_name(client: AsyncClient, headers: dict, model_ref_id: str) -> str:
    resp = await client.get(f"/api/v1/model-refs/{model_ref_id}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["name"]


async def _apply(client: AsyncClient, headers: dict, manifest: dict, mode: str):
    return await client.post(
        "/api/v1/manifest/apply", headers=headers, json={"manifest": manifest, "mode": mode}
    )


@pytest.mark.asyncio
async def test_draft_apply_keeps_live_and_unset_fields(client: AsyncClient):
    org = await create_org_with_agent(client)
    h = org.headers
    agent = (await client.get(f"/api/v1/agents/{org.agent_id}", headers=h)).json()
    tool = await client.post(
        "/api/v1/tools",
        headers=h,
        json={"name": f"t-{uuid.uuid4().hex[:6]}", "description": "d", "tool_type": "function"},
    )
    assert tool.status_code == 201, tool.text
    await client.put(
        f"/api/v1/agents/{org.agent_id}", headers=h, json={"tool_ids": [tool.json()["id"]]}
    )

    resp = await _apply(
        client, h, {"version": 1, "agent": {"name": agent["name"], "instructions": "Be terse."}}, "draft"
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["draft"] is True

    draft = (await client.get(f"/api/v1/agents/{org.agent_id}/draft", headers=h)).json()
    assert draft["system_message"] == "Be terse."
    assert draft["tool_ids"] == [tool.json()["id"]]
    live = (await client.get(f"/api/v1/agents/{org.agent_id}", headers=h)).json()
    assert live["system_message"] == "You are a test agent."


@pytest.mark.asyncio
async def test_unknown_names_are_listed_with_422(client: AsyncClient):
    org = await create_org_with_agent(client)
    manifest = {"version": 1, "agent": {"name": "x", "tools": ["ghost"], "knowledge": ["void"]}}
    resp = await _apply(client, org.headers, manifest, "create")
    assert resp.status_code == 422, resp.text
    assert "ghost" in resp.text and "void" in resp.text


@pytest.mark.asyncio
async def test_create_export_round_trip_and_ship(client: AsyncClient):
    org = await create_org_with_agent(client)
    h = org.headers
    model = await _model_name(client, h, org.model_ref_id)
    manifest = {
        "version": 1,
        "agent": {"name": f"hr-{uuid.uuid4().hex[:6]}", "instructions": "v1", "model": model,
                  "temperature": 0.5, "tools": [], "knowledge": []},
        "judge": {"name": "quality", "rubric": {"accuracy": "1-5"},
                  "prompt_template": "Rate {{ agent_response }} against {{ rubric }}"},
        "suites": [SUITE],
    }

    created = await _apply(client, h, manifest, "create")
    assert created.status_code == 200, created.text
    assert created.json()["created"] is True
    agent_id = created.json()["agent_id"]
    assert (await _apply(client, h, manifest, "create")).status_code == 409

    exported = await client.get(f"/api/v1/agents/{agent_id}/manifest", headers=h, params={"judge": "quality"})
    assert exported.status_code == 200, exported.text
    assert exported.json() == manifest

    changed = {**manifest, "agent": {**manifest["agent"], "instructions": "v2"}}
    shipped = await _apply(client, h, changed, "ship")
    assert shipped.status_code == 200, shipped.text
    assert shipped.json()["shipped"] is True
    again = await client.get(f"/api/v1/agents/{agent_id}/manifest", headers=h)
    assert again.json()["agent"]["instructions"] == "v2"
    assert len((await client.get("/api/v1/evaluation/test-suites", headers=h)).json()["items"]) == 1
