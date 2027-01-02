"""Stored provider keys: ciphertext at rest, last4 only in responses — requires DATABASE_URL."""

import os
import uuid

import pytest
from cryptography.fernet import Fernet
from httpx import AsyncClient
from sqlalchemy import text

from apex.core.database import AsyncSessionLocal
from tests.integration.api.conftest import register_and_login

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)


@pytest.mark.asyncio
async def test_stored_key_is_ciphertext_and_get_shows_last4(client: AsyncClient, monkeypatch):
    from apex.core.config import settings

    monkeypatch.setattr(settings, "apex_encryption_key", Fernet.generate_key().decode())
    token = await register_and_login(
        client, f"pk-{uuid.uuid4().hex[:8]}@test.com", "Test1234!", f"Org-{uuid.uuid4().hex[:8]}"
    )
    headers = {"Authorization": f"Bearer {token}"}
    api_key = "sk-" + "x" * 20

    created = await client.post("/api/v1/connections", headers=headers, json={
        "name": "stored", "connection_type": "vendor_api", "provider": "openai",
        "auth_type": "stored", "api_key": api_key,
    })
    assert created.status_code == 201, created.text
    conn_id = created.json()["id"]

    async with AsyncSessionLocal() as session:
        stored = (
            await session.execute(
                text("SELECT api_key_encrypted FROM connections WHERE id = :id"), {"id": conn_id}
            )
        ).scalar_one()
    assert stored and api_key not in stored

    got = await client.get(f"/api/v1/connections/{conn_id}", headers=headers)
    assert got.status_code == 200
    body = got.json()
    assert body["api_key_last4"] == api_key[-4:]
    assert body["auth_type"] == "stored"
    assert api_key not in got.text and stored not in got.text


@pytest.mark.asyncio
async def test_delete_connection_with_agent_is_409_listing_agent(client: AsyncClient):
    from tests.integration.api.conftest import create_org_with_agent

    org = await create_org_with_agent(client)
    agent = await client.get(f"/api/v1/agents/{org.agent_id}", headers=org.headers)
    name = agent.json()["name"]

    for suffix in ("", "?force=true"):
        resp = await client.delete(f"/api/v1/connections/{org.connection_id}{suffix}", headers=org.headers)
        assert resp.status_code == 409, resp.text
        assert name in resp.json()["detail"]
    assert (
        await client.get(f"/api/v1/connections/{org.connection_id}", headers=org.headers)
    ).status_code == 200


@pytest.mark.asyncio
async def test_permission_migration_gives_custom_agent_role_connections_view(client: AsyncClient):
    import importlib.util
    from pathlib import Path

    from apex.core.database import AsyncSessionLocal

    path = next(
        (Path(__file__).resolve().parents[3] / "migrations" / "versions").glob("d6a3c9e4f218_*.py")
    )
    spec = importlib.util.spec_from_file_location("perm_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    reg = await client.post("/api/v1/auth/register", json={
        "email": f"pm-{uuid.uuid4().hex[:8]}@test.com", "password": "Test1234!",
        "organization_name": f"Org-{uuid.uuid4().hex[:8]}",
    })
    assert reg.status_code in (200, 201), reg.text
    org_id = reg.json()["user"]["current_org_id"]
    ids = {}
    async with AsyncSessionLocal() as session:
        for name, perms in (
            ("builder", '["agents:create"]'),
            ("viewer", '["knowledge:view"]'),
            ("has-it", '["agents:view", "connections:view"]'),
        ):
            ids[name] = (
                await session.execute(
                    text(
                        "INSERT INTO roles (id, organization_id, name, permissions, is_system, "
                        "created_at, updated_at) VALUES (gen_random_uuid(), :org, :name, "
                        "CAST(:perms AS jsonb), false, now(), now()) RETURNING id"
                    ),
                    {"org": org_id, "name": name, "perms": perms},
                )
            ).scalar_one()
        await session.execute(text(migration.UPGRADE_SQL))
        await session.commit()
        rows = dict(
            (await session.execute(
                text("SELECT name, permissions FROM roles WHERE organization_id = :org"),
                {"org": org_id},
            )).all()
        )
    assert "connections:view" in rows["builder"] and "agents:create" in rows["builder"]
    assert "connections:view" not in rows["viewer"]
    assert rows["has-it"].count("connections:view") == 1


@pytest.mark.asyncio
async def test_create_connection_with_default_model_creates_model_ref(client: AsyncClient):
    token = await register_and_login(
        client, f"dm-{uuid.uuid4().hex[:8]}@test.com", "Test1234!", f"Org-{uuid.uuid4().hex[:8]}"
    )
    headers = {"Authorization": f"Bearer {token}"}

    created = await client.post("/api/v1/connections", headers=headers, json={
        "name": "one-step", "connection_type": "vendor_api", "provider": "mock",
        "auth_type": "none", "default_model": "mock-small",
    })
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["default_model_ref_id"]

    ref = await client.get(f"/api/v1/model-refs/{body['default_model_ref_id']}", headers=headers)
    assert ref.status_code == 200
    assert ref.json()["runtime_id"] == "mock-small"
    assert ref.json()["connection_id"] == body["id"]


@pytest.mark.asyncio
async def test_create_connection_without_default_model_has_no_model_ref(client: AsyncClient):
    token = await register_and_login(
        client, f"nm-{uuid.uuid4().hex[:8]}@test.com", "Test1234!", f"Org-{uuid.uuid4().hex[:8]}"
    )
    headers = {"Authorization": f"Bearer {token}"}
    created = await client.post("/api/v1/connections", headers=headers, json={
        "name": "plain", "connection_type": "vendor_api", "provider": "mock", "auth_type": "none",
    })
    assert created.status_code == 201, created.text
    assert created.json()["default_model_ref_id"] is None
    assert (await client.get("/api/v1/model-refs", headers=headers)).json() == []


@pytest.mark.asyncio
async def test_failed_connection_create_leaves_no_model_ref(client: AsyncClient):
    token = await register_and_login(
        client, f"fm-{uuid.uuid4().hex[:8]}@test.com", "Test1234!", f"Org-{uuid.uuid4().hex[:8]}"
    )
    headers = {"Authorization": f"Bearer {token}"}
    bad = await client.post("/api/v1/connections", headers=headers, json={
        "name": "bad", "connection_type": "vendor_api", "provider": "openai",
        "auth_type": "stored", "default_model": "gpt-4o-mini",
    })
    assert bad.status_code == 422 or bad.status_code == 400, bad.text
    assert (await client.get("/api/v1/model-refs", headers=headers)).json() == []
