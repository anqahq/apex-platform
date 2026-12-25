"""Conversation state stores: Postgres-backed and in-memory."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apex.models.conversation_state import ConversationStateRecord
from apex.repositories.conversation_state_repository import ConversationStateRepository
from apex.storage.conversation_state import (
    ConversationState,
    ConversationStateMetadata,
    state_key,
    principal_pattern,
)

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ConversationStateStore(Protocol):
    """Interface shared by every conversation state backend."""

    async def get(self, principal: str, conversation_id: UUID) -> ConversationState | None: ...

    async def set(self, principal: str, conversation_id: UUID, state: ConversationState) -> None: ...

    async def delete(self, principal: str, conversation_id: UUID) -> None: ...

    async def delete_all_for_principal(self, principal: str) -> int: ...


class MemoryConversationStateStore:
    """In-process dict-backed store for conversation state. No external dependencies.

    Suitable for single-process deployments. State is lost on restart.
    """

    def __init__(self) -> None:
        self._store: dict[str, ConversationState] = {}

    async def get(self, principal: str, conversation_id: UUID) -> ConversationState | None:
        return self._store.get(state_key(principal, conversation_id))

    async def set(self, principal: str, conversation_id: UUID, state: ConversationState) -> None:
        self._store[state_key(principal, conversation_id)] = state

    async def delete(self, principal: str, conversation_id: UUID) -> None:
        key = state_key(principal, conversation_id)
        self._store.pop(key, None)
        logger.debug("Deleted conversation state: %s", key)

    async def delete_all_for_principal(self, principal: str) -> int:
        prefix = principal_pattern(principal).rstrip("*")
        keys = [k for k in self._store if k.startswith(prefix)]
        for key in keys:
            del self._store[key]
        if keys:
            logger.info("Deleted %d conversation state key(s) for principal %s", len(keys), principal)
        return len(keys)


class PostgresConversationStateStore:
    """Postgres-backed store. Opens its own short transaction per call.

    Rows inactive for longer than ``ttl_seconds`` count as missing (sliding: every
    write resets it); ``delete_expired`` removes them physically.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        ttl_seconds: int = 86400,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._session_factory = session_factory
        self._ttl = timedelta(seconds=ttl_seconds)
        self._clock = clock

    async def get(self, principal: str, conversation_id: UUID) -> ConversationState | None:
        async with self._session_factory() as session:
            row = await ConversationStateRepository(session).get_fresh(
                principal, conversation_id, self._clock() - self._ttl
            )
            return None if row is None else row_to_state(row)

    async def set(self, principal: str, conversation_id: UUID, state: ConversationState) -> None:
        now = self._clock()
        async with self._session_factory() as session:
            await ConversationStateRepository(session).upsert(
                principal=principal,
                conversation_id=conversation_id,
                agent_id=UUID(state.metadata.agent_id),
                messages=state.messages,
                message_count=len(state.messages),
                created_at=_parse_iso(state.metadata.created_at, now),
                last_activity_at=now,
            )
            await session.commit()

    async def delete(self, principal: str, conversation_id: UUID) -> None:
        async with self._session_factory() as session:
            await ConversationStateRepository(session).delete_one(principal, conversation_id)
            await session.commit()

    async def delete_all_for_principal(self, principal: str) -> int:
        async with self._session_factory() as session:
            count = await ConversationStateRepository(session).delete_for_principal(principal)
            await session.commit()
        if count:
            logger.info("Deleted %d conversation state row(s) for principal %s", count, principal)
        return count

    async def delete_expired(self) -> int:
        async with self._session_factory() as session:
            count = await ConversationStateRepository(session).delete_inactive_before(
                self._clock() - self._ttl
            )
            await session.commit()
        return count


def _parse_iso(value: str, default: datetime) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return default
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def row_to_state(row: ConversationStateRecord) -> ConversationState:
    return ConversationState(
        messages=list(row.messages or []),
        metadata=ConversationStateMetadata(
            conversation_id=str(row.conversation_id),
            principal=row.principal,
            agent_id=str(row.agent_id),
            created_at=row.created_at.isoformat(),
            last_activity_at=row.last_activity_at.isoformat(),
            message_count=row.message_count,
        ),
    )


def build_conversation_state_store(
    backend: str,
    session_factory: async_sessionmaker[AsyncSession],
    ttl_seconds: int,
) -> ConversationStateStore:
    """Select the store for ``CONVERSATION_STATE_BACKEND`` (``postgres`` or ``memory``)."""
    if backend == "postgres":
        return PostgresConversationStateStore(session_factory, ttl_seconds)
    if backend == "memory":
        return MemoryConversationStateStore()
    raise ValueError(f"Unknown CONVERSATION_STATE_BACKEND: {backend!r} (expected 'postgres' or 'memory')")
