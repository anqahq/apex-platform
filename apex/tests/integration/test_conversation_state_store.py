"""PostgresConversationStateStore / ConversationStateRepository against the real schema."""

import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import delete, select

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)

TTL = 3600
PRINCIPAL = f"conv-state-test-{uuid.uuid4()}"


def _state(agent_id, conversation_id, messages, at):
    from apex.storage.conversation_state import ConversationState, ConversationStateMetadata

    return ConversationState(
        messages=messages,
        metadata=ConversationStateMetadata(
            conversation_id=str(conversation_id), principal=PRINCIPAL, agent_id=str(agent_id),
            created_at=at.isoformat(), last_activity_at=at.isoformat(), message_count=len(messages),
        ),
    )


async def _seed_agent(session) -> uuid.UUID:
    from apex.models.agent import Agent
    from apex.models.connection import Connection
    from apex.models.model_ref import ModelRef
    from apex.models.user import Organization

    org = Organization(name=f"cs-{uuid.uuid4()}", slug=f"cs-{uuid.uuid4()}")
    session.add(org)
    await session.flush()
    conn = Connection(
        organization_id=org.id, name="c", connection_type="vendor_api", provider="mock", auth_type="none"
    )
    session.add(conn)
    await session.flush()
    ref = ModelRef(organization_id=org.id, name="m", runtime_id="mock", connection_id=conn.id)
    session.add(ref)
    await session.flush()
    agent = Agent(organization_id=org.id, name="a", model_ref_id=ref.id)
    session.add(agent)
    await session.flush()
    return agent.id


@pytest_asyncio.fixture
async def env():
    from apex.core.database import AsyncSessionLocal, engine
    from apex.models.conversation_state import ConversationStateRecord

    async with AsyncSessionLocal() as s:
        agent_a, agent_b = await _seed_agent(s), await _seed_agent(s)
        await s.commit()
    clock = {"now": datetime.now(timezone.utc)}
    from apex.storage.conversation_state_store import PostgresConversationStateStore

    store = PostgresConversationStateStore(AsyncSessionLocal, TTL, clock=lambda: clock["now"])
    yield store, clock, agent_a, agent_b, AsyncSessionLocal
    async with AsyncSessionLocal() as s:
        await s.execute(delete(ConversationStateRecord).where(ConversationStateRecord.principal == PRINCIPAL))
        await s.commit()
    await engine.dispose()


async def test_set_then_get_roundtrip(env):
    store, clock, agent, _, _ = env
    cid = uuid.uuid4()
    await store.set(PRINCIPAL, cid, _state(agent, cid, [{"role": "user", "content": "hi"}], clock["now"]))
    got = await store.get(PRINCIPAL, cid)
    assert got is not None
    assert got.messages == [{"role": "user", "content": "hi"}]
    assert got.metadata.message_count == 1 and got.metadata.agent_id == str(agent)
    assert await store.get(PRINCIPAL, uuid.uuid4()) is None


async def test_set_upserts_existing_conversation(env):
    from apex.models.conversation_state import ConversationStateRecord

    store, clock, agent, _, Session = env
    cid = uuid.uuid4()
    await store.set(PRINCIPAL, cid, _state(agent, cid, [{"role": "user", "content": "a"}], clock["now"]))
    clock["now"] += timedelta(minutes=1)
    msgs = [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}]
    await store.set(PRINCIPAL, cid, _state(agent, cid, msgs, clock["now"]))

    async with Session() as s:
        rows = (await s.execute(
            select(ConversationStateRecord).where(
                ConversationStateRecord.principal == PRINCIPAL,
                ConversationStateRecord.conversation_id == cid,
            )
        )).scalars().all()
    assert len(rows) == 1
    assert rows[0].messages == msgs and rows[0].message_count == 2
    assert rows[0].last_activity_at == clock["now"]


async def test_get_fresh_expires_after_ttl(env):
    store, clock, agent, _, _ = env
    cid = uuid.uuid4()
    await store.set(PRINCIPAL, cid, _state(agent, cid, [{"role": "user", "content": "x"}], clock["now"]))
    clock["now"] += timedelta(seconds=TTL - 5)
    assert await store.get(PRINCIPAL, cid) is not None
    clock["now"] += timedelta(seconds=10)
    assert await store.get(PRINCIPAL, cid) is None
    assert await store.delete_expired() >= 1


async def test_delete_inactive_before_for_org_only_touches_that_org(env):
    from apex.models.conversation_state import ConversationStateRecord
    from apex.repositories.conversation_state_repository import ConversationStateRepository
    from apex.models.agent import Agent

    store, clock, agent_a, agent_b, Session = env
    cid_a, cid_b = uuid.uuid4(), uuid.uuid4()
    await store.set(PRINCIPAL, cid_a, _state(agent_a, cid_a, [{"role": "user", "content": "a"}], clock["now"]))
    await store.set(PRINCIPAL, cid_b, _state(agent_b, cid_b, [{"role": "user", "content": "b"}], clock["now"]))

    async with Session() as s:
        org_a = (await s.execute(select(Agent.organization_id).where(Agent.id == agent_a))).scalar_one()
        deleted = await ConversationStateRepository(s).delete_inactive_before_for_org(
            org_a, clock["now"] + timedelta(days=1)
        )
        await s.commit()
    assert deleted == 1

    async with Session() as s:
        left = (await s.execute(
            select(ConversationStateRecord.conversation_id).where(ConversationStateRecord.principal == PRINCIPAL)
        )).scalars().all()
    assert left == [cid_b]
