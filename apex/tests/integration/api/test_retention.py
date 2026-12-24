"""Integration tests for retention policy API endpoints and worker.

Requires DATABASE_URL env var (real Postgres). Skipped otherwise.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import fakeredis.aioredis as fakeredis
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)


@pytest_asyncio.fixture(scope="module")
async def client():
    from apex.api.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


async def _register_login(client: AsyncClient, suffix: str) -> tuple[str, str]:
    """Register a new org and return (token, org_id)."""
    email = f"retention-{suffix}@test.example"
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "Test1234!", "organization_name": f"Ret-{suffix}"},
    )
    assert resp.status_code in (200, 201), resp.text
    data = resp.json()
    return data["access_token"], data["user"]["organization_id"]


# ── GET/PUT /orgs/retention ────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_get_retention_defaults(client: AsyncClient):
    """GET returns null/false defaults when no policy row exists."""
    token, _ = await _register_login(client, str(uuid.uuid4())[:8])
    with patch("apex.api.dependencies.settings") as s:
        s.is_enterprise = True
        resp = await client.get(
            "/api/v1/orgs/retention",
            headers={"Authorization": f"Bearer {token}"},
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["retain_conversations_days"] is None
    assert data["retain_audit_logs_days"] is None
    assert data["enabled"] is False


@pytest.mark.asyncio
async def test_put_retention_saves_and_returns(client: AsyncClient):
    token, org_id = await _register_login(client, str(uuid.uuid4())[:8])
    with patch("apex.api.dependencies.settings") as s, patch(
        "apex.api.v1.routes.orgs.settings"
    ) as rs:
        s.is_enterprise = True
        rs.retention_audit_floor_days = 30
        resp = await client.put(
            f"/api/v1/orgs/{org_id}/retention",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "retain_conversations_days": 90,
                "retain_audit_logs_days": 365,
                "retain_eval_scores_days": None,
                "enabled": False,
            },
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["retain_conversations_days"] == 90
    assert data["retain_audit_logs_days"] == 365
    assert data["retain_eval_scores_days"] is None
    assert data["enabled"] is False


@pytest.mark.asyncio
async def test_put_retention_audit_floor_rejected(client: AsyncClient):
    """retain_audit_logs_days below floor → 400."""
    token, org_id = await _register_login(client, str(uuid.uuid4())[:8])
    with patch("apex.api.dependencies.settings") as s, patch(
        "apex.api.v1.routes.orgs.settings"
    ) as rs:
        s.is_enterprise = True
        rs.retention_audit_floor_days = 30
        resp = await client.put(
            f"/api/v1/orgs/{org_id}/retention",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "retain_conversations_days": None,
                "retain_audit_logs_days": 7,
                "retain_eval_scores_days": None,
                "enabled": False,
            },
        )
    assert resp.status_code == 400
    assert "compliance floor" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_put_retention_cross_org_forbidden(client: AsyncClient):
    """Org A token cannot set policy for org B."""
    token_a, _ = await _register_login(client, str(uuid.uuid4())[:8])
    _, org_b = await _register_login(client, str(uuid.uuid4())[:8])

    with patch("apex.api.dependencies.settings") as s, patch(
        "apex.api.v1.routes.orgs.settings"
    ) as rs:
        s.is_enterprise = True
        rs.retention_audit_floor_days = 30
        resp = await client.put(
            f"/api/v1/orgs/{org_b}/retention",
            headers={"Authorization": f"Bearer {token_a}"},
            json={"retain_conversations_days": 30, "retain_audit_logs_days": None, "retain_eval_scores_days": None, "enabled": False},
        )
    assert resp.status_code == 403


# ── retention_worker.run_once (DB integration) ────────────────────────────────

@pytest.mark.asyncio
async def test_worker_deletes_old_chat_events_keeps_new():
    """Worker deletes ChatEvents older than cutoff; newer rows survive."""
    from apex.core.database import AsyncSessionLocal
    from apex.models.chat_event import ChatEvent
    from apex.models.user import Organization, User
    from apex.retention_worker import run_once
    from apex.repositories.retention_repository import RetentionPolicyRepository

    redis = fakeredis.FakeRedis(decode_responses=True)

    async with AsyncSessionLocal() as session:
        # Create a minimal org + agent for FK
        org = Organization(name=f"ret-worker-{uuid.uuid4()}", slug=f"rw-{uuid.uuid4()}")
        session.add(org)
        await session.flush()

        # Patch agents FK by inserting a fake agent_id not in DB (SET NULL on delete covers this)
        fake_agent_id = uuid.uuid4()

        now = datetime.now(timezone.utc)
        old_event = ChatEvent(
            organization_id=org.id,
            agent_id=fake_agent_id,
            created_at=now - timedelta(days=60),
            success=True,
        )
        new_event = ChatEvent(
            organization_id=org.id,
            agent_id=fake_agent_id,
            created_at=now - timedelta(days=5),
            success=True,
        )
        session.add_all([old_event, new_event])
        await session.flush()
        old_id = old_event.id
        new_id = new_event.id

        # Create retention policy: delete conversations older than 30d
        await RetentionPolicyRepository(session).upsert(
            org.id,
            retain_conversations_days=30,
            retain_audit_logs_days=None,
            retain_eval_scores_days=None,
            enabled=True,
        )
        await session.commit()

    async with AsyncSessionLocal() as session:
        await run_once(session, redis)

    async with AsyncSessionLocal() as session:
        from sqlalchemy import select

        old_exists = (await session.execute(select(ChatEvent).where(ChatEvent.id == old_id))).scalar_one_or_none()
        new_exists = (await session.execute(select(ChatEvent).where(ChatEvent.id == new_id))).scalar_one_or_none()

    assert old_exists is None, "old event should be deleted"
    assert new_exists is not None, "new event should survive"


@pytest.mark.asyncio
async def test_worker_idempotent_second_run():
    """Running the worker twice deletes 0 rows on the second pass."""
    from apex.core.database import AsyncSessionLocal
    from apex.models.chat_event import ChatEvent
    from apex.models.user import Organization
    from apex.retention_worker import run_once
    from apex.repositories.retention_repository import RetentionPolicyRepository

    redis = fakeredis.FakeRedis(decode_responses=True)
    now = datetime.now(timezone.utc)

    async with AsyncSessionLocal() as session:
        org = Organization(name=f"ret-idem-{uuid.uuid4()}", slug=f"ri-{uuid.uuid4()}")
        session.add(org)
        await session.flush()

        old_event = ChatEvent(
            organization_id=org.id,
            agent_id=uuid.uuid4(),
            created_at=now - timedelta(days=60),
            success=True,
        )
        session.add(old_event)
        await RetentionPolicyRepository(session).upsert(
            org.id,
            retain_conversations_days=30,
            retain_audit_logs_days=None,
            retain_eval_scores_days=None,
            enabled=True,
        )
        await session.commit()

    async with AsyncSessionLocal() as session:
        result1 = await run_once(session, redis)

    async with AsyncSessionLocal() as session:
        result2 = await run_once(session, redis)

    assert result1[org.id]["chat_events"] >= 1
    assert result2[org.id]["chat_events"] == 0


@pytest.mark.asyncio
async def test_worker_org_isolation():
    """Policy for org A must never delete rows belonging to org B."""
    from apex.core.database import AsyncSessionLocal
    from apex.models.chat_event import ChatEvent
    from apex.models.user import Organization
    from apex.retention_worker import run_once
    from apex.repositories.retention_repository import RetentionPolicyRepository
    from sqlalchemy import select

    redis = fakeredis.FakeRedis(decode_responses=True)
    now = datetime.now(timezone.utc)

    async with AsyncSessionLocal() as session:
        org_a = Organization(name=f"ret-a-{uuid.uuid4()}", slug=f"ra-{uuid.uuid4()}")
        org_b = Organization(name=f"ret-b-{uuid.uuid4()}", slug=f"rb-{uuid.uuid4()}")
        session.add_all([org_a, org_b])
        await session.flush()

        event_b = ChatEvent(
            organization_id=org_b.id,
            agent_id=uuid.uuid4(),
            created_at=now - timedelta(days=60),
            success=True,
        )
        session.add(event_b)
        event_b_id = None

        await RetentionPolicyRepository(session).upsert(
            org_a.id,
            retain_conversations_days=30,
            retain_audit_logs_days=None,
            retain_eval_scores_days=None,
            enabled=True,
        )
        await session.commit()
        event_b_id = event_b.id

    async with AsyncSessionLocal() as session:
        await run_once(session, redis)

    async with AsyncSessionLocal() as session:
        still_there = (
            await session.execute(select(ChatEvent).where(ChatEvent.id == event_b_id))
        ).scalar_one_or_none()

    assert still_there is not None, "org B's event must not be deleted by org A's policy"
