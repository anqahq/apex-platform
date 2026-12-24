"""Integration tests for POST /api/v1/evaluation/export."""

from __future__ import annotations

import json
import os
import uuid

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
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac


async def _register_and_login(client: AsyncClient, email: str, org: str) -> str:
    resp = await client.post("/api/v1/auth/register", json={
        "email": email,
        "password": "TestPass123!",
        "organization_name": org,
    })
    assert resp.status_code in (200, 201)
    return resp.json()["access_token"]


async def _seed_scored_conversation(client: AsyncClient, token: str) -> str:
    """Save a conversation and create a completed eval run with a score. Returns saved_conv id."""
    from apex.core.database import AsyncSessionLocal
    from apex.models.evaluation import EvaluationRun, EvaluationScore, SavedConversation
    from sqlalchemy import select

    # Get org_id from token
    resp = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    org_id = resp.json()["organization_id"]

    async with AsyncSessionLocal() as db:
        conv = SavedConversation(
            organization_id=org_id,
            conversation_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            label="seed-conv",
            messages=[
                {"role": "user", "content": "What is 2+2?"},
                {"role": "assistant", "content": "4"},
            ],
        )
        db.add(conv)
        await db.flush()

        run = EvaluationRun(
            organization_id=org_id,
            scope_type="single",
            scope_payload={},
            judge_config_snapshot={"model": "mock"},
            status="completed",
        )
        db.add(run)
        await db.flush()

        score = EvaluationScore(
            run_id=run.id,
            conversation_id=conv.conversation_id,
            saved_conversation_id=conv.id,
            scores={"accuracy": 5, "tone": 4},
            human_score=4.5,
        )
        db.add(score)
        await db.commit()
        return str(conv.id)


@pytest.mark.asyncio
async def test_export_403_in_community_edition(client: AsyncClient, monkeypatch):
    from apex.core import config
    monkeypatch.setattr(config.settings, "is_enterprise", False)
    token = await _register_and_login(client, f"ft_ce_{uuid.uuid4().hex[:6]}@test.com", f"CE-{uuid.uuid4().hex[:4]}")
    resp = await client.post(
        "/api/v1/evaluation/export",
        json={"format": "openai_jsonl"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_export_jsonl_for_seeded_scored_conversations(client: AsyncClient, monkeypatch):
    from apex.core import config
    monkeypatch.setattr(config.settings, "is_enterprise", True)
    token = await _register_and_login(client, f"ft_jsonl_{uuid.uuid4().hex[:6]}@test.com", f"FT-{uuid.uuid4().hex[:4]}")
    await _seed_scored_conversation(client, token)
    resp = await client.post(
        "/api/v1/evaluation/export",
        json={"format": "openai_jsonl"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    for line in resp.text.strip().splitlines():
        parsed = json.loads(line)
        assert "messages" in parsed


@pytest.mark.asyncio
async def test_export_sets_content_disposition_attachment(client: AsyncClient, monkeypatch):
    from apex.core import config
    monkeypatch.setattr(config.settings, "is_enterprise", True)
    token = await _register_and_login(client, f"ft_cd_{uuid.uuid4().hex[:6]}@test.com", f"FT2-{uuid.uuid4().hex[:4]}")
    resp = await client.post(
        "/api/v1/evaluation/export",
        json={"format": "csv"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    cd = resp.headers.get("content-disposition", "")
    assert "attachment" in cd
    assert ".csv" in cd


@pytest.mark.asyncio
async def test_export_min_human_score_filter(client: AsyncClient, monkeypatch):
    from apex.core import config
    monkeypatch.setattr(config.settings, "is_enterprise", True)
    token = await _register_and_login(client, f"ft_hs_{uuid.uuid4().hex[:6]}@test.com", f"FT3-{uuid.uuid4().hex[:4]}")
    await _seed_scored_conversation(client, token)
    # high floor — seed conv has human_score=4.5, so floor=5.0 should exclude it
    resp = await client.post(
        "/api/v1/evaluation/export",
        json={"format": "openai_jsonl", "min_human_score": 5.0},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.text.strip() == ""


@pytest.mark.asyncio
async def test_export_org_isolation(client: AsyncClient, monkeypatch):
    from apex.core import config
    monkeypatch.setattr(config.settings, "is_enterprise", True)
    token_a = await _register_and_login(client, f"ft_oa_{uuid.uuid4().hex[:6]}@test.com", f"OrgA-{uuid.uuid4().hex[:4]}")
    token_b = await _register_and_login(client, f"ft_ob_{uuid.uuid4().hex[:6]}@test.com", f"OrgB-{uuid.uuid4().hex[:4]}")
    await _seed_scored_conversation(client, token_a)
    # Org B export should be empty (no seeded data for org B)
    resp = await client.post(
        "/api/v1/evaluation/export",
        json={"format": "openai_jsonl"},
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert resp.status_code == 200
    assert resp.text.strip() == ""
