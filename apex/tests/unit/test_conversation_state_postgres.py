"""Postgres conversation state store (repository mocked), selection, cleanup job and Redis lifetime."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from apex.jobs import handlers
from apex.jobs.context import JobContext
from apex.jobs.enqueue import CONVERSATION_STATE_CLEANUP
from apex.jobs.worker import PERIODIC_JOBS
from apex.storage import conversation_state_store as store_mod
from apex.storage.conversation_state import ConversationState, ConversationStateMetadata
from apex.storage.conversation_state_store import (
    MemoryConversationStateStore,
    PostgresConversationStateStore,
    build_conversation_state_store,
)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def _factory(session):
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=session)
    cm.__aexit__ = AsyncMock(return_value=False)
    return MagicMock(return_value=cm)


def _state(agent_id) -> ConversationState:
    meta = ConversationStateMetadata("c", "p", str(agent_id), NOW.isoformat(), NOW.isoformat(), 1)
    return ConversationState(messages=[{"role": "user", "content": "hi"}], metadata=meta)


@pytest.mark.asyncio
async def test_get_treats_rows_older_than_ttl_as_missing():
    session, repo = MagicMock(), MagicMock()
    repo.get_fresh = AsyncMock(return_value=None)
    store = PostgresConversationStateStore(_factory(session), ttl_seconds=60, clock=lambda: NOW)
    with patch.object(store_mod, "ConversationStateRepository", return_value=repo):
        assert await store.get("p", uuid4()) is None
    assert repo.get_fresh.call_args.args[2] == NOW - timedelta(seconds=60)


@pytest.mark.asyncio
async def test_get_maps_row_to_state():
    cid, aid = uuid4(), uuid4()
    row = SimpleNamespace(
        messages=[{"role": "user", "content": "hi"}], conversation_id=cid, principal="p",
        agent_id=aid, created_at=NOW, last_activity_at=NOW, message_count=1,
    )
    repo = MagicMock()
    repo.get_fresh = AsyncMock(return_value=row)
    store = PostgresConversationStateStore(_factory(MagicMock()), clock=lambda: NOW)
    with patch.object(store_mod, "ConversationStateRepository", return_value=repo):
        state = await store.get("p", cid)
    assert state is not None
    assert state.messages == row.messages
    assert state.metadata.agent_id == str(aid)
    assert state.metadata.message_count == 1


@pytest.mark.asyncio
async def test_set_resets_activity_clock_and_commits():
    session, repo = MagicMock(), MagicMock()
    session.commit = AsyncMock()
    repo.upsert = AsyncMock()
    aid, cid = uuid4(), uuid4()
    later = NOW + timedelta(hours=2)
    store = PostgresConversationStateStore(_factory(session), clock=lambda: later)
    with patch.object(store_mod, "ConversationStateRepository", return_value=repo):
        await store.set("p", cid, _state(aid))
    kw = repo.upsert.call_args.kwargs
    assert kw["last_activity_at"] == later
    assert kw["created_at"] == NOW
    assert kw["agent_id"] == aid and kw["conversation_id"] == cid
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_delete_expired_uses_ttl_cutoff():
    session, repo = MagicMock(), MagicMock()
    session.commit = AsyncMock()
    repo.delete_inactive_before = AsyncMock(return_value=3)
    store = PostgresConversationStateStore(_factory(session), ttl_seconds=3600, clock=lambda: NOW)
    with patch.object(store_mod, "ConversationStateRepository", return_value=repo):
        assert await store.delete_expired() == 3
    repo.delete_inactive_before.assert_awaited_once_with(NOW - timedelta(hours=1))


def test_backend_selection():
    f = MagicMock()
    assert isinstance(build_conversation_state_store("postgres", f, 10), PostgresConversationStateStore)
    assert isinstance(build_conversation_state_store("memory", f, 10), MemoryConversationStateStore)
    with pytest.raises(ValueError):
        build_conversation_state_store("redis", f, 10)


def test_cleanup_is_hourly_periodic_job_with_handler():
    job = next(p for p in PERIODIC_JOBS if p.job_type == CONVERSATION_STATE_CLEANUP)
    assert job.interval == timedelta(hours=1)
    assert CONVERSATION_STATE_CLEANUP in handlers.build_default_handlers(MagicMock())


@pytest.mark.asyncio
async def test_cleanup_handler_deletes_expired():
    ctx = JobContext(MagicMock(), SimpleNamespace(conversation_state_ttl_seconds=60), 1, MagicMock(), AsyncMock())
    with patch.object(handlers, "PostgresConversationStateStore") as cls:
        cls.return_value.delete_expired = AsyncMock(return_value=2)
        await handlers.conversation_state_cleanup_handler({}, ctx)
    cls.assert_called_once_with(ctx.session_factory, 60)
    cls.return_value.delete_expired.assert_awaited_once()


@pytest.mark.asyncio
async def test_redis_client_exists_with_postgres_backend(monkeypatch):
    from apex.api import main
    from apex.core.config import settings

    fake_redis = MagicMock()
    fake_redis.aclose = AsyncMock()
    monkeypatch.setattr(settings, "conversation_state_backend", "postgres")
    monkeypatch.setattr(main, "connect_redis", AsyncMock(return_value=fake_redis))
    monkeypatch.setattr(main, "close_db", AsyncMock())
    monkeypatch.setattr(
        "apex.ml.rag.embeddings.create_embedding_service_from_settings",
        MagicMock(side_effect=RuntimeError("skip embeddings")),
    )
    async with main.lifespan(main.app):
        assert main.app.state.redis is fake_redis
        assert isinstance(main.app.state.conversation_state_store, PostgresConversationStateStore)
    fake_redis.aclose.assert_awaited_once()


@pytest.mark.asyncio
async def test_connect_redis_returns_none_when_unreachable():
    from apex.api import main

    with patch.object(main, "Redis") as redis_cls:
        redis_cls.from_url.return_value.ping = AsyncMock(side_effect=ConnectionError("down"))
        assert await main.connect_redis("redis://nowhere") is None
