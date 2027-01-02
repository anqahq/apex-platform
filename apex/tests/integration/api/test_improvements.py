"""POST /evaluation/improvements: permission guard and org scoping (no model call is reached).

Requires DATABASE_URL env var (real Postgres). Skipped otherwise.
"""

from __future__ import annotations

import os
import uuid

import pytest
from httpx import AsyncClient

from tests.integration.api.conftest import create_org_with_agent

pytestmark = [
    pytest.mark.skipif(
        not os.getenv("DATABASE_URL"),
        reason="DATABASE_URL not set — skipping integration tests",
    ),
]

URL = "/api/v1/evaluation/improvements"


@pytest.mark.asyncio
async def test_read_only_key_gets_403(client: AsyncClient):
    org = await create_org_with_agent(client)
    created = await client.post(
        "/api/v1/api-keys", headers=org.headers, json={"name": "ro", "scopes": ["evaluation:read"]}
    )
    headers = {"Authorization": f"Bearer {created.json()['plaintext_key']}"}

    resp = await client.post(
        URL, headers=headers, json={"agent_id": org.agent_id, "score_ids": [str(uuid.uuid4())]}
    )

    assert resp.status_code == 403, resp.text


@pytest.mark.asyncio
async def test_foreign_agent_and_unknown_scores_are_404(client: AsyncClient):
    mine = await create_org_with_agent(client)
    other = await create_org_with_agent(client)

    foreign_agent = await client.post(
        URL, headers=mine.headers, json={"agent_id": other.agent_id, "score_ids": [str(uuid.uuid4())]}
    )
    unknown_score = await client.post(
        URL, headers=mine.headers, json={"agent_id": mine.agent_id, "score_ids": [str(uuid.uuid4())]}
    )

    assert foreign_agent.status_code == 404, foreign_agent.text
    assert unknown_score.status_code == 404, unknown_score.text
    draft = await client.get(f"/api/v1/agents/{mine.agent_id}/draft", headers=mine.headers)
    assert draft.status_code == 404


WEAK = "/api/v1/evaluation/weak-spots"


@pytest.mark.asyncio
async def test_weak_spots_needs_evaluation_read(client: AsyncClient):
    org = await create_org_with_agent(client)

    ok = await client.get(WEAK, headers=org.headers)
    assert ok.status_code == 200, ok.text
    assert ok.json()["clusters"] == []

    async def key(scopes: list[str]) -> dict:
        created = await client.post(
            "/api/v1/api-keys", headers=org.headers, json={"name": "k", "scopes": scopes}
        )
        return {"Authorization": f"Bearer {created.json()['plaintext_key']}"}

    allowed = await client.get(WEAK, headers=await key(["evaluation:read"]))
    denied = await client.get(WEAK, headers=await key(["chat:send"]))
    builder = await client.get(WEAK, headers=await key(["agents:write"]))
    assert allowed.status_code == 200, allowed.text
    assert builder.status_code == 200, builder.text
    assert denied.status_code == 403, denied.text

