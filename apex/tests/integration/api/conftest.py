"""Shared fixtures for API integration tests."""

import hmac
import hashlib
import os
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

# Skip all integration tests if no test DB is configured
pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)


@pytest_asyncio.fixture(autouse=True)
async def _dispose_engine():
    """Tests that use AsyncSessionLocal directly (no ``client``) also run on their own
    event loop; drop pooled asyncpg connections after each so none cross loops."""
    yield
    if os.getenv("DATABASE_URL"):
        from apex.core.database import engine

        await engine.dispose()


def _signed_license_key() -> str:
    from apex.core.config import _LICENSE_HMAC_KEY

    payload = "integration-tests"
    return f"{payload}." + hmac.new(_LICENSE_HMAC_KEY, payload.encode(), hashlib.sha256).hexdigest()


@pytest.fixture
def enterprise(monkeypatch):
    """Turn enterprise mode on by setting the underlying license key (is_enterprise is a
    read-only property derived from it)."""
    from apex.core.config import settings

    monkeypatch.setattr(settings, "apex_license_key", _signed_license_key())


@pytest.fixture
def community(monkeypatch):
    from apex.core.config import settings

    monkeypatch.setattr(settings, "apex_license_key", "")


@pytest_asyncio.fixture
async def client():
    # Function scope: each test runs on its own event loop, and the app's global
    # engine pools asyncpg connections bound to the loop that created them.
    # Dispose the pool after every test so no connection crosses loops.
    from apex.api.main import app
    from apex.core.database import engine

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac
    await engine.dispose()


async def register_and_login(client: AsyncClient, email: str, password: str, org_name: str) -> str:
    """Register a new user+org and return a JWT token."""
    resp = await client.post("/api/v1/auth/register", json={
        "email": email,
        "password": password,
        "organization_name": org_name,
    })
    assert resp.status_code in (200, 201), f"register failed: {resp.text}"
    data = resp.json()
    return data["access_token"]


async def create_model_ref(client: AsyncClient, token: str) -> str:
    """Create a connection + model ref for the caller's org and return the model_ref id."""
    headers = {"Authorization": f"Bearer {token}"}
    conn = await client.post("/api/v1/connections", headers=headers, json={
        "name": "test-conn",
        "connection_type": "vendor_api",
        "provider": "mock",
        "auth_type": "none",
    })
    assert conn.status_code == 201, conn.text
    ref = await client.post("/api/v1/model-refs", headers=headers, json={
        "name": "test-model",
        "runtime_id": "mock",
        "connection_id": conn.json()["id"],
    })
    assert ref.status_code == 201, ref.text
    return ref.json()["id"]
