"""ReplayService: user turns go through chat under an ephemeral principal, nothing is left behind."""

from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from apex.core.exceptions import InputBlockedError, ValidationError
from apex.services.agent_overlay import view_of
from apex.services.replay_service import ReplayService, replay_principal, user_turns
from apex.storage.conversation_state_store import (
    ConversationState,
    ConversationStateMetadata,
    MemoryConversationStateStore,
)


def test_user_turns_keeps_order_and_drops_empty_and_non_user():
    messages = [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "a"},
        {"role": "tool", "content": "t"},
        {"role": "user", "content": [{"type": "text", "text": "second"}, {"type": "image"}]},
        {"role": "user", "content": "  "},
    ]
    assert user_turns(messages) == ["first", "second"]


def _view():
    agent = MagicMock()
    agent.id, agent.organization_id = uuid4(), uuid4()
    return view_of(agent)


class _FakeChat:
    """Appends the user turn and a scripted answer to the stored state, like ChatService."""

    def __init__(self, store, fail_on=None):
        self.store, self.fail_on, self.calls = store, fail_on, []

    async def chat(self, agent_id, message, org_id, principal, conversation_id=None,
                   source="portal", agent_view=None, **_):
        self.calls.append(
            {"message": message, "principal": principal, "source": source, "view": agent_view}
        )
        if message == self.fail_on:
            raise InputBlockedError("Message blocked by guardrail.")
        state = await self.store.get(principal, conversation_id) or ConversationState(
            messages=[],
            metadata=ConversationStateMetadata(
                conversation_id=str(conversation_id), principal=principal, agent_id=str(agent_id),
                created_at="", last_activity_at="", message_count=0,
            ),
        )
        state.messages += [
            {"role": "user", "content": message},
            {"role": "assistant", "content": f"re: {message}"},
        ]
        await self.store.set(principal, conversation_id, state)


async def test_replay_runs_every_turn_as_replay_and_cleans_up():
    store, view, run_id = MemoryConversationStateStore(), _view(), uuid4()
    chat = _FakeChat(store)
    svc = ReplayService(chat, store, MagicMock())

    messages = await svc.replay(run_id, "item1", view, ["one", "two"])

    assert [m["content"] for m in messages] == ["one", "re: one", "two", "re: two"]
    assert {c["principal"] for c in chat.calls} == {replay_principal(run_id, "item1")}
    assert {c["source"] for c in chat.calls} == {"replay"}
    assert all(c["view"] is view for c in chat.calls)
    assert store._store == {}


async def test_blocked_turn_ends_replay_with_a_note():
    store = MemoryConversationStateStore()
    svc = ReplayService(_FakeChat(store, fail_on="bad"), store, MagicMock())

    messages = await svc.replay(uuid4(), "i", _view(), ["ok", "bad", "never"])

    assert [m["content"] for m in messages] == [
        "ok", "re: ok", "bad", "[replay stopped: Message blocked by guardrail.]",
    ]
    assert store._store == {}


async def test_other_errors_propagate_and_still_clean_up():
    store = MemoryConversationStateStore()
    chat = _FakeChat(store)
    chat.chat = AsyncMock(side_effect=RuntimeError("boom"))
    svc = ReplayService(chat, store, MagicMock())

    try:
        await svc.replay(uuid4(), "i", _view(), ["x"])
    except RuntimeError:
        pass
    else:
        raise AssertionError("expected RuntimeError")
    assert store._store == {}


async def test_runtime_failure_is_an_error_not_a_blocked_answer():
    """chat() wraps provider failures in ValidationError; replay must not turn them into text."""
    store = MemoryConversationStateStore()
    chat = _FakeChat(store)
    chat.chat = AsyncMock(side_effect=ValidationError("Provider error: 429"))
    svc = ReplayService(chat, store, MagicMock())

    with pytest.raises(ValidationError, match="429"):
        await svc.replay(uuid4(), "i", _view(), ["x"])
    assert store._store == {}
