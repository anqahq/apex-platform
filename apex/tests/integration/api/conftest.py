"""Shared fixtures for API integration tests."""

import os
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

# Skip all integration tests if no test DB is configured
pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)


@pytest_asyncio.fixture(scope="module")
async def client():
    from apex.api.main import app
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac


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
