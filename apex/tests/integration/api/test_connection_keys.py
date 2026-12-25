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
