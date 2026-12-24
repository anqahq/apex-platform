"""Integration tests for audit log creation and the GET /audit-logs endpoint."""

import os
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


async def _register(client: AsyncClient, email: str, org: str) -> str:
    resp = await client.post("/api/v1/auth/register", json={
        "email": email, "password": "Test1234!", "organization_name": org,
    })
    assert resp.status_code == 201, resp.text
    return resp.json()["access_token"]


@pytest.mark.asyncio
async def test_create_agent_writes_audit_row(client: AsyncClient):
    import os
    os.environ.setdefault("IS_ENTERPRISE", "true")

    token = await _register(client, "audit_agent@test.com", "AuditOrg")
    headers = {"Authorization": f"Bearer {token}"}

    agent_resp = await client.post("/api/v1/agents", json={
        "name": "AuditTestAgent", "model_ref_id": None,
    }, headers=headers)
    assert agent_resp.status_code == 201, agent_resp.text

    logs_resp = await client.get("/api/v1/audit-logs?action=agent.created", headers=headers)
    assert logs_resp.status_code == 200
    data = logs_resp.json()
    assert data["total"] >= 1
    assert any(row["action"] == "agent.created" for row in data["items"])


@pytest.mark.asyncio
async def test_audit_logs_filter_by_action(client: AsyncClient):
    token = await _register(client, "audit_filter@test.com", "FilterOrg")
    headers = {"Authorization": f"Bearer {token}"}

    logs_resp = await client.get(
        "/api/v1/audit-logs?action=webhook.deleted&limit=10", headers=headers
    )
    assert logs_resp.status_code == 200
    data = logs_resp.json()
    assert "items" in data and "total" in data


@pytest.mark.asyncio
async def test_audit_logs_org_isolation(client: AsyncClient):
    token_a = await _register(client, "audit_a@test.com", "OrgA")
    token_b = await _register(client, "audit_b@test.com", "OrgB")

    # Create an agent in OrgA
    await client.post("/api/v1/agents", json={"name": "OrgAAgent", "model_ref_id": None},
                      headers={"Authorization": f"Bearer {token_a}"})

    # OrgB should not see OrgA's logs
    resp_b = await client.get("/api/v1/audit-logs", headers={"Authorization": f"Bearer {token_b}"})
    assert resp_b.status_code == 200
    items_b = resp_b.json()["items"]
    assert all(row["user_email"] != "audit_a@test.com" for row in items_b)


@pytest.mark.asyncio
async def test_audit_logs_community_edition_returns_403(client: AsyncClient):
    import os
    os.environ["IS_ENTERPRISE"] = "false"
    try:
        token = await _register(client, "audit_comm@test.com", "CommOrg")
        resp = await client.get("/api/v1/audit-logs",
                                headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 403
    finally:
        os.environ["IS_ENTERPRISE"] = "true"
