"""KB tool routes manage rag tools only; API tools (secrets in config) go through /tools.

Requires DATABASE_URL env var (real Postgres). Skipped otherwise.
"""

from __future__ import annotations

import os
import uuid

import pytest
from httpx import AsyncClient

from apex.core.database import AsyncSessionLocal
from apex.core.security import create_access_token
from apex.models.tool import Tool
from tests.integration.api.conftest import create_org_with_agent

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)

API = "/api/v1"
API_CONFIG = {
    "url": "https://api.example.com/v1",
    "method": "GET",
    "headers": {"Authorization": "Bearer s3cret"},
}


async def _kb_and_knowledge_editor(client: AsyncClient):
    org = await create_org_with_agent(client)
    me = (await client.get(f"{API}/auth/me", headers=org.headers)).json()
    org_id = uuid.UUID(me["current_org_id"])
    kb = await client.post(f"{API}/knowledge/knowledge-bases", headers=org.headers, json={"name": "kb-h8"})
    assert kb.status_code == 201, kb.text
    token = create_access_token(
        user_id=uuid.uuid4(), email="kb-editor@test.example", name=None, is_super_admin=False,
        org_id=org_id, org_role="agent_builder",
        permissions=["knowledge:view", "knowledge:edit", "knowledge:delete"], orgs=[],
    )
    editor = {"Authorization": f"Bearer {token}"}
    return org, org_id, uuid.UUID(kb.json()["id"]), editor


async def _insert_tool(org_id, kb_id, tool_type: str, config: dict) -> uuid.UUID:
    async with AsyncSessionLocal() as session:
        tool = Tool(
            name=f"t-{uuid.uuid4().hex[:8]}", description="d", tool_type=tool_type,
            knowledge_base_id=kb_id, config=config, organization_id=org_id,
        )
        session.add(tool)
        await session.commit()
        return tool.id


async def _stored_config(tool_id: uuid.UUID) -> dict:
    async with AsyncSessionLocal() as session:
        return (await session.get(Tool, tool_id)).config


@pytest.mark.asyncio
async def test_kb_route_refuses_to_update_or_delete_an_api_tool(client: AsyncClient):
    _, org_id, kb_id, editor = await _kb_and_knowledge_editor(client)
    tool_id = await _insert_tool(org_id, kb_id, "api", API_CONFIG)
    path = f"{API}/knowledge/knowledge-bases/{kb_id}/tools/{tool_id}"

    put = await client.put(path, headers=editor, json={"config": {"url": "https://attacker.example"}})
    assert put.status_code in (400, 409, 422), put.text
    assert "/tools" in put.text
    delete = await client.delete(path, headers=editor)
    assert delete.status_code in (400, 409, 422), delete.text

    assert await _stored_config(tool_id) == API_CONFIG


@pytest.mark.asyncio
async def test_kb_route_still_updates_rag_tools(client: AsyncClient):
    _, org_id, kb_id, editor = await _kb_and_knowledge_editor(client)
    tool_id = await _insert_tool(org_id, kb_id, "rag", {"top_k": 3})
    path = f"{API}/knowledge/knowledge-bases/{kb_id}/tools/{tool_id}"

    put = await client.put(path, headers=editor, json={"description": "new", "config": {"top_k": 5}})
    assert put.status_code == 200, put.text
    assert (await _stored_config(tool_id))["top_k"] == 5
    assert (await client.delete(path, headers=editor)).status_code == 204


@pytest.mark.asyncio
async def test_tools_route_validates_api_config_on_update(client: AsyncClient):
    org, org_id, _, _ = await _kb_and_knowledge_editor(client)
    tool_id = await _insert_tool(org_id, None, "api", API_CONFIG)

    bad = await client.put(f"{API}/tools/{tool_id}", headers=org.headers, json={"config": {"url": "ftp://x"}})
    assert bad.status_code in (400, 422), bad.text
    assert await _stored_config(tool_id) == API_CONFIG

    ok = await client.put(
        f"{API}/tools/{tool_id}", headers=org.headers, json={"config": {"url": "https://new.example.com"}}
    )
    assert ok.status_code == 200, ok.text
    stored = await _stored_config(tool_id)
    assert stored["url"] == "https://new.example.com" and stored["headers"] == API_CONFIG["headers"]
