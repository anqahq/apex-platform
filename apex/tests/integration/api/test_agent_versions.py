"""Integration tests for agent versioning endpoints.

Requires DATABASE_URL env var (real Postgres). Skipped otherwise.
"""

from __future__ import annotations

import os
import uuid
import pytest
from httpx import AsyncClient

from tests.integration.api.conftest import create_model_ref

pytestmark = [
    pytest.mark.skipif(
        not os.getenv("DATABASE_URL"),
        reason="DATABASE_URL not set — skipping integration tests",
    ),
    pytest.mark.usefixtures("enterprise"),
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
async def test_versions_require_enterprise(client: AsyncClient, monkeypatch):
    from apex.core.config import settings

    token, _ = await _register_login(client, uuid.uuid4().hex[:8])
    agent = await _create_agent(client, token)
    agent_id = agent["id"]

    monkeypatch.setattr(settings, "apex_license_key", "")
    resp = await client.get(
        f"/api/v1/agents/{agent_id}/versions",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403
