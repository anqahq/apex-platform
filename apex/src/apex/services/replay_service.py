"""Replay: ask an agent config the user turns of a saved conversation and keep the new transcript."""

from __future__ import annotations

from typing import Any, Protocol
from uuid import UUID, uuid4

from apex.core.exceptions import InputBlockedError
from apex.repositories.chat_event_repository import REPLAY_SOURCE
from apex.services.agent_overlay import AgentConfigResolver, AgentView, ResolvedTarget
from apex.storage.conversation_state_store import ConversationStateStore


class ChatRunner(Protocol):
    async def chat(
        self,
        agent_id: UUID,
        user_message: str,
        organization_id: UUID,
        principal: str,
        conversation_id: UUID | None = None,
        attachments: list[dict] | None = None,
        source: str = "portal",
        token_id: UUID | None = None,
        agent_view: AgentView | None = None,
    ) -> Any: ...


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(
            b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"
        )
    return ""


def user_turns(messages: list[dict[str, Any]]) -> list[str]:
    """The user messages of a stored conversation, in order, without empty ones."""
    turns = (_text(m.get("content")) for m in messages if (m.get("role") or "").lower() == "user")
    return [t for t in turns if t.strip()]


def last_assistant_text(messages: list[dict[str, Any]] | None) -> str | None:
    """The final assistant message of a stored conversation, if it has text."""
    for m in reversed(messages or []):
        if (m.get("role") or "").lower() == "assistant" and (text := _text(m.get("content"))).strip():
            return text
    return None


def replay_principal(run_id: UUID, item: str) -> str:
    return f"replay:{run_id}:{item}"


class ReplayService:
    """Runs user turns through ``ChatService`` with a detached agent view; nothing is persisted
    but chat events (``source="replay"``) and quota use."""

    def __init__(
        self, chat: ChatRunner, store: ConversationStateStore, resolver: AgentConfigResolver
    ) -> None:
        self.chat = chat
        self.store = store
        self.resolver = resolver

    async def resolve_target(
        self, agent_id: UUID, organization_id: UUID, target: str
    ) -> ResolvedTarget:
        return await self.resolver.resolve(agent_id, organization_id, target)

    async def replay(
        self, run_id: UUID, item: str, view: AgentView, user_messages: list[str]
    ) -> list[dict[str, Any]]:
        """The new transcript (stored message format). A turn blocked by a guardrail or PII rule
        ends the replay with a closing assistant note, so the judge sees what happened."""
        principal = replay_principal(run_id, item)
        conversation_id = uuid4()
        stopped: tuple[str, str] | None = None
        try:
            for message in user_messages:
                try:
                    await self.chat.chat(
                        view.id,
                        message,
                        view.organization_id,
                        principal,
                        conversation_id=conversation_id,
                        source=REPLAY_SOURCE,
                        agent_view=view,
                    )
                except InputBlockedError as e:
                    stopped = (message, str(e))
                    break
            state = await self.store.get(principal, conversation_id)
            messages = list(state.messages) if state else []
        finally:
            await self.store.delete(principal, conversation_id)
        if stopped:
            message, reason = stopped
            messages += [
                {"role": "user", "content": message},
                {"role": "assistant", "content": f"[replay stopped: {reason}]"},
            ]
        return messages
