"""Integration tests for RBAC roles — requires DATABASE_URL."""

import os
import uuid
import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)



async def _register(client: AsyncClient, email: str, password: str = "Test1234!", org_name: str = "") -> dict:
    local, domain = email.split("@")
    email = f"{local}-{uuid.uuid4().hex[:8]}@{domain}"
    resp = await client.post("/api/v1/auth/register", json={
        "email": email,
        "password": password,
        "organization_name": org_name or f"Org-{email}",
    })
    assert resp.status_code in (200, 201), resp.text
    return resp.json()


# ── Built-in roles seeded on org creation ────────────────────────────────────

@pytest.mark.asyncio
async def test_builtin_roles_seeded_on_register(client: AsyncClient, enterprise):
    data = await _register(client, "rbac-seed@test.com")
    token = data["access_token"]

    resp = await client.get(
        "/api/v1/roles",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, resp.text
    names = {r["name"] for r in resp.json()}
    assert {"admin", "agent_builder", "analyst", "end_user"}.issubset(names)


# ── System role protection ────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_system_role_cannot_be_deleted(client: AsyncClient, enterprise):
    data = await _register(client, "rbac-sysrole@test.com")
    token = data["access_token"]

    roles = (await client.get("/api/v1/roles", headers={"Authorization": f"Bearer {token}"})).json()
    admin = next(r for r in roles if r["name"] == "admin")

    resp = await client.delete(
        f"/api/v1/roles/{admin['id']}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_system_role_cannot_be_patched(client: AsyncClient, enterprise):
    data = await _register(client, "rbac-syspatch@test.com")
    token = data["access_token"]

    roles = (await client.get("/api/v1/roles", headers={"Authorization": f"Bearer {token}"})).json()
    admin = next(r for r in roles if r["name"] == "admin")

    resp = await client.patch(
        f"/api/v1/roles/{admin['id']}",
        json={"name": "hacked"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403


# ── Custom role creation ──────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_create_custom_role(client: AsyncClient, enterprise):
    data = await _register(client, "rbac-custom@test.com")
    token = data["access_token"]

    resp = await client.post(
        "/api/v1/roles",
        json={"name": "reviewer", "permissions": ["evaluation:view", "knowledge:view"]},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201, resp.text
    role = resp.json()
    assert role["name"] == "reviewer"
    assert not role["is_system"]
    assert "evaluation:view" in role["permissions"]


# ── Org isolation ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_org_isolation(client: AsyncClient, enterprise):
    data_a = await _register(client, "rbac-org-a@test.com", org_name="Org-A")
    data_b = await _register(client, "rbac-org-b@test.com", org_name="Org-B")

    # Create a role in org-A
    role_resp = await client.post(
        "/api/v1/roles",
        json={"name": "org-a-role", "permissions": ["agents:view"]},
        headers={"Authorization": f"Bearer {data_a['access_token']}"},
    )
    assert role_resp.status_code == 201

    # Org-B cannot see org-A's custom role
    roles_b = (
        await client.get("/api/v1/roles", headers={"Authorization": f"Bearer {data_b['access_token']}"})
    ).json()
    assert all(r["name"] != "org-a-role" for r in roles_b)
