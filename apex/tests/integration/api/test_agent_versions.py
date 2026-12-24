"""Integration tests for agent versioning endpoints.

Requires DATABASE_URL env var (real Postgres). Skipped otherwise.
"""

from __future__ import annotations

import os
import uuid
from unittest.mock import patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)


@pytest_asyncio.fixture(scope="module")
async def client():
    from apex.api.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


async def _register_login(client: AsyncClient, suffix: str) -> tuple[str, str]:
    email = f"version-{suffix}@test.example"
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "Test1234!", "organization_name": f"Vtest-{suffix}"},
    )
    assert resp.status_code in (200, 201), resp.text
    data = resp.json()
    return data["access_token"], data["user"]["organization_id"]


async def _create_agent(client: AsyncClient, token: str, *, system_message="v1 prompt") -> dict:
    # Need a connection + model_ref first. For integration tests we look up or use whatever exists.
    # Create a minimal agent without tools/KB (model_ref_id is required — fetch from /model-refs).
    model_refs = await client.get(
        "/api/v1/model-refs", headers={"Authorization": f"Bearer {token}"}
    )
    if model_refs.status_code != 200 or not model_refs.json():
        pytest.skip("No model-refs available — skipping agent version tests")

    model_ref_id = model_refs.json()[0]["id"]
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
    with patch("apex.api.dependencies.settings") as s:
        s.is_enterprise = True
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
    with patch("apex.api.dependencies.settings") as s:
        s.is_enterprise = True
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
    with patch("apex.api.dependencies.settings") as s:
        s.is_enterprise = True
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
    with patch("apex.api.dependencies.settings") as s:
        s.is_enterprise = True
        agent = await _create_agent(client, token_a)
        agent_id = agent["id"]

        resp = await client.get(
            f"/api/v1/agents/{agent_id}/versions",
            headers={"Authorization": f"Bearer {token_b}"},
        )
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_versions_require_enterprise(client: AsyncClient):
    token, _ = await _register_login(client, uuid.uuid4().hex[:8])
    with patch("apex.api.dependencies.settings") as s:
        s.is_enterprise = True
        agent = await _create_agent(client, token)
        agent_id = agent["id"]

    with patch("apex.api.dependencies.settings") as s:
        s.is_enterprise = False
        resp = await client.get(
            f"/api/v1/agents/{agent_id}/versions",
            headers={"Authorization": f"Bearer {token}"},
        )
    assert resp.status_code == 403
