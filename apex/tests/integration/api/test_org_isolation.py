"""Integration tests: cross-org resource isolation.

Verifies that org A cannot read, update, or delete resources owned by org B.
Requires DATABASE_URL in environment (skipped otherwise — see conftest.py).
"""

import uuid
import pytest
from httpx import AsyncClient

from tests.integration.api.conftest import register_and_login


@pytest.mark.asyncio
async def test_tool_isolation(client: AsyncClient):
    """Org B cannot read, update, or delete a tool created by org A."""
    suffix = uuid.uuid4().hex[:8]

    token_a = await register_and_login(
        client, f"orga-{suffix}@test.com", "password123", f"Org A {suffix}"
    )
    token_b = await register_and_login(
        client, f"orgb-{suffix}@test.com", "password123", f"Org B {suffix}"
    )

    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # Org A creates a tool
    resp = await client.post(
        "/api/v1/tools",
        json={"name": f"secret-tool-{suffix}", "description": "Org A only", "tool_type": "function"},
        headers=headers_a,
    )
    assert resp.status_code == 201, resp.text
    tool_id = resp.json()["id"]

    # Org B cannot read it
    resp = await client.get(f"/api/v1/tools/{tool_id}", headers=headers_b)
    assert resp.status_code == 404

    # Org B cannot update it
    resp = await client.put(
        f"/api/v1/tools/{tool_id}",
        json={"description": "pwned"},
        headers=headers_b,
    )
    assert resp.status_code == 404

    # Org B cannot delete it
    resp = await client.delete(f"/api/v1/tools/{tool_id}", headers=headers_b)
    assert resp.status_code == 404

    # Org A can still read its own tool
    resp = await client.get(f"/api/v1/tools/{tool_id}", headers=headers_a)
    assert resp.status_code == 200
    assert resp.json()["id"] == tool_id


@pytest.mark.asyncio
async def test_knowledge_base_isolation(client: AsyncClient):
    """Org B cannot read or delete a knowledge base created by org A."""
    suffix = uuid.uuid4().hex[:8]

    token_a = await register_and_login(
        client, f"kb-orga-{suffix}@test.com", "password123", f"KB Org A {suffix}"
    )
    token_b = await register_and_login(
        client, f"kb-orgb-{suffix}@test.com", "password123", f"KB Org B {suffix}"
    )

    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # Org A creates a knowledge base
    resp = await client.post(
        "/api/v1/knowledge/knowledge-bases",
        json={"name": f"Private KB {suffix}", "description": "Org A only"},
        headers=headers_a,
    )
    assert resp.status_code == 201, resp.text
    kb_id = resp.json()["id"]

    # Org B cannot read it
    resp = await client.get(f"/api/v1/knowledge/knowledge-bases/{kb_id}", headers=headers_b)
    assert resp.status_code == 404

    # Org B cannot delete it
    resp = await client.delete(f"/api/v1/knowledge/knowledge-bases/{kb_id}", headers=headers_b)
    assert resp.status_code == 404

    # Org A can still access its own KB
    resp = await client.get(f"/api/v1/knowledge/knowledge-bases/{kb_id}", headers=headers_a)
    assert resp.status_code == 200
    assert resp.json()["id"] == kb_id
