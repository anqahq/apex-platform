"""Integration tests for agent versioning endpoints.

Requires DATABASE_URL env var (real Postgres). Skipped otherwise.
"""

from __future__ import annotations

import os
import uuid
import pytest
from httpx import AsyncClient

from tests.integration.api.conftest import create_model_ref, create_org_with_agent

pytestmark = [
    pytest.mark.skipif(
        not os.getenv("DATABASE_URL"),
        reason="DATABASE_URL not set — skipping integration tests",
    ),
]



async def _register_login(client: AsyncClient, suffix: str) -> tuple[str, str]:
    email = f"version-{suffix}@test.example"
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "Test1234!", "organization_name": f"Vtest-{suffix}"},
    )
    assert resp.status_code in (200, 201), resp.text
    data = resp.json()
    return data["access_token"], data["user"]["current_org_id"]


async def _create_agent(client: AsyncClient, token: str, *, system_message="v1 prompt") -> dict:
    model_ref_id = await create_model_ref(client, token)
    resp = await client.post(
        "/api/v1/agents",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": f"ver-test-{uuid.uuid4().hex[:6]}",
            "model_ref_id": model_ref_id,
            "system_message": system_message,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.mark.asyncio
async def test_edit_then_version_listed(client: AsyncClient):
    token, _ = await _register_login(client, uuid.uuid4().hex[:8])
    agent = await _create_agent(client, token, system_message="original")
    agent_id = agent["id"]

    # PATCH to trigger a pre-edit snapshot
    resp = await client.patch(
        f"/api/v1/agents/{agent_id}",
        headers={"Authorization": f"Bearer {token}"},
        json={"system_message": "updated"},
    )
    # may be PUT or PATCH depending on route — try PUT if PATCH not found
    if resp.status_code == 405:
        resp = await client.put(
            f"/api/v1/agents/{agent_id}",
            headers={"Authorization": f"Bearer {token}"},
            json={"system_message": "updated"},
        )
    assert resp.status_code == 200, resp.text

    resp = await client.get(
        f"/api/v1/agents/{agent_id}/versions",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, resp.text
    versions = resp.json()
    assert len(versions) >= 1
    # Newest first: most recent version's config holds the pre-edit state
    assert versions[0]["config"]["system_message"] == "original"


@pytest.mark.asyncio
async def test_restore_brings_back_prompt_and_tools(client: AsyncClient):
    token, _ = await _register_login(client, uuid.uuid4().hex[:8])
    agent = await _create_agent(client, token, system_message="before edit")
    agent_id = agent["id"]

    # Edit to create a version snapshot
    await client.put(
        f"/api/v1/agents/{agent_id}",
        headers={"Authorization": f"Bearer {token}"},
        json={"system_message": "after edit"},
    )

    # List versions and get the snapshot version number (oldest = lowest number)
    versions_resp = await client.get(
        f"/api/v1/agents/{agent_id}/versions",
        headers={"Authorization": f"Bearer {token}"},
    )
    versions = versions_resp.json()
    # The snapshot for "before edit" state
    snap = min(versions, key=lambda v: v["version_number"])

    # Restore
    resp = await client.post(
        f"/api/v1/agents/{agent_id}/versions/{snap['version_number']}/restore",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, resp.text
    restored = resp.json()
    assert restored["system_message"] == "before edit"


@pytest.mark.asyncio
async def test_restore_recorded_as_new_version(client: AsyncClient):
    token, _ = await _register_login(client, uuid.uuid4().hex[:8])
    agent = await _create_agent(client, token)
    agent_id = agent["id"]

    await client.put(
        f"/api/v1/agents/{agent_id}",
        headers={"Authorization": f"Bearer {token}"},
        json={"system_message": "edit 1"},
    )

    versions_before = await client.get(
        f"/api/v1/agents/{agent_id}/versions",
        headers={"Authorization": f"Bearer {token}"},
    )
    count_before = len(versions_before.json())

    snap_number = versions_before.json()[-1]["version_number"]  # oldest
    await client.post(
        f"/api/v1/agents/{agent_id}/versions/{snap_number}/restore",
        headers={"Authorization": f"Bearer {token}"},
    )

    versions_after = await client.get(
        f"/api/v1/agents/{agent_id}/versions",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert len(versions_after.json()) == count_before + 1
    newest = versions_after.json()[0]
    assert newest["note"] and "before restore" in newest["note"]


@pytest.mark.asyncio
async def test_versions_org_isolation(client: AsyncClient):
    token_a, _ = await _register_login(client, uuid.uuid4().hex[:8])
    token_b, _ = await _register_login(client, uuid.uuid4().hex[:8])
    agent = await _create_agent(client, token_a)
    agent_id = agent["id"]

    resp = await client.get(
        f"/api/v1/agents/{agent_id}/versions",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_draft_put_get_ship_delete(client: AsyncClient):
    token, _ = await _register_login(client, uuid.uuid4().hex[:8])
    h = {"Authorization": f"Bearer {token}"}
    agent = await _create_agent(client, token, system_message="live")
    agent_id = agent["id"]
    url = f"/api/v1/agents/{agent_id}/draft"

    assert (await client.get(url, headers=h)).status_code == 404

    body = {"model_ref_id": agent["model_ref_id"], "system_message": "drafted"}
    resp = await client.put(url, headers=h, json=body)
    assert resp.status_code == 200, resp.text
    assert (await client.get(url, headers=h)).json()["system_message"] == "drafted"

    resp = await client.post(f"{url}/ship", headers=h, json={"note": "go"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["system_message"] == "drafted"
    assert (await client.get(url, headers=h)).status_code == 404

    versions = (await client.get(f"/api/v1/agents/{agent_id}/versions", headers=h)).json()
    assert versions[0]["note"] == "go"
    assert versions[0]["config"]["system_message"] == "drafted"
    assert versions[1]["note"] == "before shipping draft"
    assert versions[1]["config"]["system_message"] == "live"

    await client.put(url, headers=h, json=body)
    assert (await client.delete(url, headers=h)).status_code == 204
    assert (await client.delete(url, headers=h)).status_code == 404


@pytest.mark.asyncio
async def test_draft_rejects_foreign_model_ref(client: AsyncClient):
    token, _ = await _register_login(client, uuid.uuid4().hex[:8])
    other_token, _ = await _register_login(client, uuid.uuid4().hex[:8])
    agent = await _create_agent(client, token)
    foreign_ref = await create_model_ref(client, other_token)

    resp = await client.put(
        f"/api/v1/agents/{agent['id']}/draft",
        headers={"Authorization": f"Bearer {token}"},
        json={"model_ref_id": foreign_ref},
    )
    assert resp.status_code in (400, 422), resp.text


@pytest.mark.asyncio
async def test_draft_other_org_is_404(client: AsyncClient):
    token, _ = await _register_login(client, uuid.uuid4().hex[:8])
    other_token, _ = await _register_login(client, uuid.uuid4().hex[:8])
    agent = await _create_agent(client, token)

    resp = await client.put(
        f"/api/v1/agents/{agent['id']}/draft",
        headers={"Authorization": f"Bearer {other_token}"},
        json={"model_ref_id": agent["model_ref_id"]},
    )
    assert resp.status_code == 404, resp.text


@pytest.mark.asyncio
async def test_partial_draft_ship_keeps_unsent_config(client: AsyncClient):
    org = await create_org_with_agent(client)
    h = org.headers
    kb = await client.post("/api/v1/knowledge/knowledge-bases", headers=h, json={"name": "keep-kb"})
    assert kb.status_code == 201, kb.text
    kb_id = kb.json()["id"]
    pii = {"input_action": "redact"}
    resp = await client.put(
        f"/api/v1/agents/{org.agent_id}",
        headers=h,
        json={"pii_config": pii, "knowledge_base_ids": [kb_id], "max_iterations": 25},
    )
    assert resp.status_code == 200, resp.text

    url = f"/api/v1/agents/{org.agent_id}/draft"
    resp = await client.put(
        url, headers=h, json={"model_ref_id": org.model_ref_id, "system_message": "partial"}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["knowledge_base_ids"] == [kb_id]

    assert (await client.post(f"{url}/ship", headers=h, json={})).status_code == 200
    agent = (await client.get(f"/api/v1/agents/{org.agent_id}", headers=h)).json()
    assert agent["system_message"] == "partial"
    assert agent["max_iterations"] == 25
    # AgentResponse does not expose pii_config, so read the shipped config from its version
    versions = (await client.get(f"/api/v1/agents/{org.agent_id}/versions", headers=h)).json()
    shipped = versions[0]["config"]
    assert shipped["pii_config"] == pii
    assert shipped["knowledge_base_ids"] == [kb_id]
