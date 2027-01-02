"""Sensitive read routes against a real org: end_user is refused, analyst/builder/admin get in as intended.

Tokens are minted for the org's built-in roles (permissions as seeded in role_repository), so the
routes run with their real services and database.

Requires DATABASE_URL env var (real Postgres). Skipped otherwise.
"""

from __future__ import annotations

import os
import uuid

import pytest
from httpx import AsyncClient

from apex.core.security import create_access_token, expand_permissions
from apex.repositories.role_repository import _BUILTIN_ROLES
from tests.integration.api.conftest import create_org_with_agent

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)

API = "/api/v1"
ID = uuid.uuid4()

EVALUATION_GETS = [
    "/evaluation/judge-configs",
    f"/evaluation/judge-configs/{ID}",
    "/evaluation/saved-conversations",
    f"/evaluation/saved-conversations/{ID}",
    "/evaluation/runs",
    f"/evaluation/runs/{ID}",
    f"/evaluation/runs/{ID}/scores",
    "/evaluation/trends",
    "/evaluation/test-suites",
    f"/evaluation/test-suites/{ID}",
    f"/evaluation/test-suites/{ID}/runs",
    f"/evaluation/test-suites/{ID}/compare?new_run_id={ID}&baseline_run_id={ID}",
    f"/evaluation/checks/{ID}",
    "/evaluation/weak-spots",
]
ADMIN_GETS = ["/webhooks", f"/webhooks/{ID}", f"/webhooks/{ID}/deliveries", "/orgs/retention"]


async def _role_headers(client: AsyncClient, org_headers: dict, role: str) -> dict:
    me = (await client.get(f"{API}/auth/me", headers=org_headers)).json()
    token = create_access_token(
        user_id=uuid.uuid4(),
        email=f"{role}@test.example",
        name=None,
        is_super_admin=False,
        org_id=uuid.UUID(me["current_org_id"]),
        org_role=role,
        permissions=expand_permissions(_BUILTIN_ROLES[role]),
        orgs=[],
    )
    return {"Authorization": f"Bearer {token}"}


async def _status(client: AsyncClient, headers: dict, path: str) -> int:
    return (await client.get(f"{API}{path}", headers=headers)).status_code


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["agent_builder", "analyst", "admin"])
async def test_evaluation_readers_get_in(client: AsyncClient, role: str):
    org = await create_org_with_agent(client)
    headers = await _role_headers(client, org.headers, role)

    for path in EVALUATION_GETS:
        code = await _status(client, headers, path)
        assert code != 403, (role, path)
    assert await _status(client, headers, "/evaluation/runs") == 200
    assert await _status(client, headers, "/evaluation/saved-conversations") == 200


@pytest.mark.asyncio
async def test_end_user_cannot_read_evaluation_data(client: AsyncClient):
    org = await create_org_with_agent(client)
    headers = await _role_headers(client, org.headers, "end_user")

    for path in EVALUATION_GETS:
        assert await _status(client, headers, path) == 403, path


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["end_user", "analyst", "agent_builder"])
async def test_webhooks_retention_and_public_tokens_need_admin_or_editor(client: AsyncClient, role: str):
    org = await create_org_with_agent(client)
    headers = await _role_headers(client, org.headers, role)

    for path in ADMIN_GETS:
        assert await _status(client, headers, path) == 403, (role, path)
    token_path = f"/agents/{org.agent_id}/public-tokens"
    assert await _status(client, headers, token_path) == (200 if role == "agent_builder" else 403)


@pytest.mark.asyncio
async def test_admin_reads_webhooks_retention_and_public_tokens(client: AsyncClient):
    org = await create_org_with_agent(client)
    headers = await _role_headers(client, org.headers, "admin")

    assert await _status(client, headers, "/webhooks") == 200
    assert await _status(client, headers, "/orgs/retention") == 200
    assert await _status(client, headers, f"/agents/{org.agent_id}/public-tokens") == 200


@pytest.mark.asyncio
async def test_quota_usage_stays_readable_by_members(client: AsyncClient):
    org = await create_org_with_agent(client)
    headers = await _role_headers(client, org.headers, "end_user")

    assert await _status(client, headers, "/orgs/quota") != 403


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["end_user", "analyst"])
async def test_tools_need_tools_view(client: AsyncClient, role: str):
    org = await create_org_with_agent(client)
    headers = await _role_headers(client, org.headers, role)

    assert await _status(client, headers, "/tools") == 403
    assert await _status(client, headers, f"/tools/{ID}") == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["agent_builder", "admin"])
async def test_tools_readable_by_builder_and_admin(client: AsyncClient, role: str):
    org = await create_org_with_agent(client)
    headers = await _role_headers(client, org.headers, role)

    assert await _status(client, headers, "/tools") == 200


@pytest.mark.asyncio
async def test_model_refs_embed_the_connection_only_with_connections_view(client: AsyncClient):
    org = await create_org_with_agent(client)

    async def first(role: str) -> dict:
        headers = await _role_headers(client, org.headers, role)
        resp = await client.get(f"{API}/model-refs", headers=headers)
        assert resp.status_code == 200, resp.text
        return resp.json()[0]

    assert (await first("end_user"))["connection"] is None
    assert (await first("agent_builder"))["connection"]["id"] == org.connection_id
    assert (await first("analyst"))["connection"]["id"] == org.connection_id
