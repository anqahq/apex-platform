"""Evaluation service: orchestrate runs, load turns (Redis/inline), call judge, persist scores."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, replace
from typing import Any
from uuid import UUID

from apex.repositories.connection_repository import ConnectionRepository
from apex.services.connection_keys import ConnectionKeyHealth, guard_model_url, is_auth_failure, resolve_connection_key
from apex.ml.evaluation.judge import JudgeConfig, JudgeResult, TurnInput, create_judge_model, run_judge
from apex.services.agent_overlay import TARGET_SAVED
from apex.services.replay_service import ReplayService, user_turns
from apex.ml.evaluation.turn_resolver import messages_to_full_transcript, messages_to_turn_input
from apex.models.evaluation import EvaluationRun
from apex.repositories.evaluation_repository import (
    EvaluationRunRepository,
    EvaluationScoreRepository,
    SavedConversationRepository,
)
from apex.core.error_safety import safe_error_message
from apex.runtime import AgentRuntime, ModelClient
from apex.runtime.factory import build_runtime
from apex.storage.conversation_state_store import ConversationStateStore

logger = logging.getLogger(__name__)

_JUDGE_CONCURRENCY = 10


@dataclass
class ScopeItem:
    """One item to evaluate in a run: conversation + turn + turn input."""

    conversation_id: UUID
    turn_index: int
    turn: TurnInput
    saved_conversation_id: UUID | None = None
    messages: list[dict[str, Any]] | None = None
    replayed_messages: list[dict[str, Any]] | None = None


# Scope payload formats (see IMPLEMENTATION_PLAN Phase 1.4):
# - single + ref: {"conversation_id": "...", "user_id": "...", "turn_index": 0}
# - single + saved: {"saved_conversation_id": "..."}  # messages from DB snapshot
# - single + inline: {"inline": {"user_message": "...", "agent_response": "...", "tool_calls_summary": null}, "conversation_id": "..."}
# - batch: {"items": [{"conversation_id": "...", "user_id": "...", "turn_index": 0} | {"conversation_id": "...", "inline": {...}}, ...]}
# - conversation: {"conversation_id": "...", "user_id": "..."} or {"saved_conversation_id": "..."}  # latter uses DB snapshot


class EvaluationService:
    """Orchestrates evaluation runs: create run, resolve scope, run judge, persist scores."""

    def __init__(
        self,
        run_repo: EvaluationRunRepository,
        score_repo: EvaluationScoreRepository,
        conversation_state_store: ConversationStateStore | None = None,
        saved_conversation_repo: SavedConversationRepository | None = None,
        webhook_service=None,
        runtime: AgentRuntime | None = None,
        connection_repo: ConnectionRepository | None = None,
        key_health: ConnectionKeyHealth | None = None,
        replay_service: ReplayService | None = None,
    ):
        self.replay_service = replay_service
        self.connection_repo = connection_repo
        self.key_health = key_health
        self.runtime = runtime or build_runtime()
        self.run_repo = run_repo
        self.score_repo = score_repo
        self.conversation_state_store = conversation_state_store
        self.saved_conversation_repo = saved_conversation_repo
        self.webhook_service = webhook_service

    async def _judge_connection(self, config: JudgeConfig, organization_id: UUID):
        """The saved connection a judge config points at, if any (still existing)."""
        if not (config.connection_id and self.connection_repo):
            return None
        try:
            connection_id = UUID(config.connection_id)
        except ValueError:
            return None
        return await self.connection_repo.get_for_org(connection_id, organization_id)

    async def create_run(
        self,
        scope_type: str,
        scope_payload: dict[str, Any],
        judge_config_snapshot: dict[str, Any],
        organization_id: UUID,
        agent_id: UUID | None = None,
        judge_config_id: UUID | None = None,
        name: str | None = None,
        target: str | None = None,
        agent_version_number: int | None = None,
    ) -> EvaluationRun:
        """Create an evaluation run (status=pending). Caller must commit the session."""
        run = await self.run_repo.create(
            name=name,
            scope_type=scope_type,
            scope_payload=scope_payload,
            judge_config_snapshot=judge_config_snapshot,
            status="pending",
            organization_id=organization_id,
            agent_id=agent_id,
            judge_config_id=judge_config_id,
            target=target,
            agent_version_number=agent_version_number,
        )
        logger.info("Created evaluation run %s (scope_type=%s)", run.id, scope_type)
        return run

    async def get_scope_items(
        self,
        scope_type: str,
        scope_payload: dict[str, Any],
        organization_id: UUID | None = None,
    ) -> list[ScopeItem]:
        """Resolve scope to a list of (conversation_id, turn_index, TurnInput). Loads from Redis when refs are used."""
        items: list[ScopeItem] = []
        if scope_type == "single":
            one = self._resolve_single_item(scope_payload)
            if one is not None:
                items.append(one)
        elif scope_type == "batch":
            batch_list = [r for r in (scope_payload.get("items") or []) if isinstance(r, dict)]
            resolved = await asyncio.gather(*(
                self._resolve_batch_item(raw, organization_id=organization_id)
                for raw in batch_list
            ))
            items = [item for item in resolved if item is not None]
        return items

    def _resolve_single_item(self, payload: dict[str, Any]) -> ScopeItem | None:
        """Resolve a single scope payload (sync: inline only; ref needs async)."""
        inline = payload.get("inline")
        if isinstance(inline, dict):
            conv_id = payload.get("conversation_id")
            if not conv_id:
                return None
            try:
                cid = UUID(conv_id) if isinstance(conv_id, str) else conv_id
            except (TypeError, ValueError):
                return None
            turn = TurnInput(
                user_message=str(inline.get("user_message", "")),
                agent_response=str(inline.get("agent_response", "")),
                tool_calls_summary=inline.get("tool_calls_summary"),
            )
            return ScopeItem(conversation_id=cid, turn_index=0, turn=turn)
        # Ref form: need async load; cannot resolve here
        return None

    async def _resolve_batch_item(
        self,
        raw: dict[str, Any],
        organization_id: UUID | None = None,
    ) -> ScopeItem | None:
        """Resolve one batch item: saved_conversation_id, inline, or Redis ref."""
        saved_id_raw = raw.get("saved_conversation_id")
        if saved_id_raw is not None and organization_id is not None and self.saved_conversation_repo:
            try:
                saved_id = UUID(saved_id_raw) if isinstance(saved_id_raw, str) else saved_id_raw
            except (TypeError, ValueError):
                return None
            items = await self._resolve_from_saved_conversation(
                saved_id, organization_id, "conversation", {}
            )
            return items[0] if items else None

        inline = raw.get("inline")
        conv_id = raw.get("conversation_id")
        if not conv_id:
            return None
        try:
            cid = UUID(conv_id) if isinstance(conv_id, str) else conv_id
        except (TypeError, ValueError):
            return None
        if isinstance(inline, dict):
            turn = TurnInput(
                user_message=str(inline.get("user_message", "")),
                agent_response=str(inline.get("agent_response", "")),
                tool_calls_summary=inline.get("tool_calls_summary"),
            )
            turn_index = int(raw.get("turn_index", 0))
            return ScopeItem(conversation_id=cid, turn_index=turn_index, turn=turn)
        # Ref: conversation_id + user_id + turn_index
        user_id_raw = raw.get("user_id")
        turn_index = int(raw.get("turn_index", 0))
        if not user_id_raw or not self.conversation_state_store:
            return None
        try:
            uid = UUID(user_id_raw) if isinstance(user_id_raw, str) else user_id_raw
        except (TypeError, ValueError):
            return None
        state = await self.conversation_state_store.get(str(uid), cid)
        if not state or not state.messages:
            return None
        turn_input = messages_to_turn_input(state.messages, turn_index)
        if turn_input is None:
            return None
        return ScopeItem(conversation_id=cid, turn_index=turn_index, turn=turn_input)

    async def _resolve_from_saved_conversation(
        self,
        saved_conversation_id: UUID,
        organization_id: UUID,
        scope_type: str,
        scope_payload: dict[str, Any],
    ) -> list[ScopeItem] | None:
        """Load messages from saved conversation snapshot (DB). Returns None if not found or no messages."""
        if not self.saved_conversation_repo:
            return None
        saved = await self.saved_conversation_repo.get_by_id_and_organization(
            saved_conversation_id, organization_id
        )
        if not saved or not saved.messages:
            return None
        cid = saved.conversation_id
        if scope_type == "conversation":
            transcript = messages_to_full_transcript(saved.messages)
            turn = TurnInput(
                user_message="",
                agent_response="",
                full_transcript=transcript,
            )
            return [
                ScopeItem(
                    conversation_id=cid,
                    turn_index=0,
                    turn=turn,
                    saved_conversation_id=saved_conversation_id,
                    messages=saved.messages,
                )
            ]
        if scope_type == "single":
            turn_index = int(scope_payload.get("turn_index", 0))
            turn_input = messages_to_turn_input(saved.messages, turn_index)
            if turn_input is None:
                return None
            return [ScopeItem(conversation_id=cid, turn_index=turn_index, turn=turn_input, saved_conversation_id=saved_conversation_id)]
        return None

    async def resolve_scope_items(
        self,
        scope_type: str,
        scope_payload: dict[str, Any],
        organization_id: UUID | None = None,
    ) -> list[ScopeItem]:
        """Resolve full scope to scope items. Uses DB snapshot when saved_conversation_id is present, else Redis."""
        saved_id_raw = scope_payload.get("saved_conversation_id")
        if (
            saved_id_raw is not None
            and organization_id is not None
        ):
            try:
                saved_id = UUID(saved_id_raw) if isinstance(saved_id_raw, str) else saved_id_raw
            except (TypeError, ValueError):
                pass
            else:
                items = await self._resolve_from_saved_conversation(
                    saved_id, organization_id, scope_type, scope_payload
                )
                if items is not None:
                    return items

        if scope_type == "conversation":
            conv_id = scope_payload.get("conversation_id")
            user_id_raw = scope_payload.get("user_id")
            if not conv_id or not user_id_raw or not self.conversation_state_store:
                return []
            try:
                cid = UUID(conv_id) if isinstance(conv_id, str) else conv_id
                uid = UUID(user_id_raw) if isinstance(user_id_raw, str) else user_id_raw
            except (TypeError, ValueError):
                return []
            state = await self.conversation_state_store.get(str(uid), cid)
            if not state or not state.messages:
                return []
            transcript = messages_to_full_transcript(state.messages)
            turn = TurnInput(
                user_message="",
                agent_response="",
                full_transcript=transcript,
            )
            return [ScopeItem(conversation_id=cid, turn_index=0, turn=turn)]
        if scope_type == "single":
            inline = scope_payload.get("inline")
            if isinstance(inline, dict):
                return await self.get_scope_items(scope_type, scope_payload)
            conv_id = scope_payload.get("conversation_id")
            user_id_raw = scope_payload.get("user_id")
            turn_index = int(scope_payload.get("turn_index", 0))
            if not conv_id or not user_id_raw or not self.conversation_state_store:
                return []
            try:
                cid = UUID(conv_id) if isinstance(conv_id, str) else conv_id
                uid = UUID(user_id_raw) if isinstance(user_id_raw, str) else user_id_raw
            except (TypeError, ValueError):
                return []
            state = await self.conversation_state_store.get(str(uid), cid)
            if not state or not state.messages:
                return []
            turn_input = messages_to_turn_input(state.messages, turn_index)
            if turn_input is None:
                return []
            return [ScopeItem(conversation_id=cid, turn_index=turn_index, turn=turn_input)]
        return await self.get_scope_items(scope_type, scope_payload, organization_id=organization_id)

    async def _replay_items(
        self, run: EvaluationRun, items: list[ScopeItem]
    ) -> tuple[list[ScopeItem], list[str]]:
        """Ask the run's target again: each item becomes the new transcript. Items that cannot
        be replayed are dropped and reported (the judge never sees a stale answer as new)."""
        if self.replay_service is None:
            raise RuntimeError("Replay is not available in this process")
        if run.agent_id is None or run.target is None:
            raise ValueError("A replay run needs an agent and a target")
        resolved = await self.replay_service.resolve_target(
            run.agent_id, run.organization_id, run.target
        )
        replayed: list[ScopeItem] = []
        errors: list[str] = []
        for item in items:
            turns = user_turns(item.messages or [])
            if not turns:
                errors.append("A saved conversation has no user messages to replay")
                continue
            key = str(item.saved_conversation_id or item.conversation_id)
            try:
                messages = await self.replay_service.replay(run.id, key, resolved.view, turns)
            except Exception as exc:
                logger.exception("Replay failed for run %s item %s", run.id, key)
                errors.append(safe_error_message(exc))
                continue
            turn = TurnInput(
                user_message="",
                agent_response="",
                full_transcript=messages_to_full_transcript(messages),
            )
            replayed.append(replace(item, turn=turn, replayed_messages=messages))
        return replayed, errors

    async def execute_run(self, run_id: UUID) -> None:
        """
        Load run, resolve scope items, run judge for each, persist scores, update run status.
        Caller must commit the session after this returns.
        """
        run = await self.run_repo.get_with_scores(run_id)
        if not run:
            logger.warning("Evaluation run %s not found", run_id)
            return
        if run.status != "pending":
            logger.info("Evaluation run %s already in status %s, skipping", run_id, run.status)
            return

        if not await self.run_repo.claim_pending(run_id):
            logger.info("Evaluation run %s was claimed by another worker, skipping", run_id)
            return
        config = JudgeConfig.from_snapshot(run.judge_config_snapshot)
        judge_conn = await self._judge_connection(config, run.organization_id)
        if judge_conn is not None:
            config.api_key = resolve_connection_key(judge_conn)
        guard_model_url(
            config.provider, judge_conn.connection_type if judge_conn else None, config.base_url
        )
        scope_items = await self.resolve_scope_items(
            run.scope_type, run.scope_payload, organization_id=run.organization_id
        )
        if not scope_items:
            await self.run_repo.update(
                run_id, status="completed", error_message="No items to evaluate"
            )
            logger.warning("Evaluation run %s had no scope items", run_id)
            return
        replay_errors: list[str] = []
        if run.target and run.target != TARGET_SAVED:
            scope_items, replay_errors = await self._replay_items(run, scope_items)
        semaphore = asyncio.Semaphore(_JUDGE_CONCURRENCY)
        judge_spec = create_judge_model(config)

        async def _judge_one(
            client: ModelClient,
            item: ScopeItem,
        ) -> tuple[ScopeItem, JudgeResult | None, str | None]:
            async with semaphore:
                try:
                    return item, await run_judge(item.turn, config, client=client), None
                except Exception as exc:
                    logger.exception(
                        "Judge failed for run %s conversation %s turn %s",
                        run_id, item.conversation_id, item.turn_index,
                    )
                    if judge_conn is not None and self.key_health and is_auth_failure(exc):
                        rejected = await self.key_health.mark_rejected(judge_conn)
                        return item, None, rejected.message
                    return item, None, safe_error_message(exc)

        async with self.runtime.client(judge_spec) as client:
            outcomes = await asyncio.gather(*(_judge_one(client, item) for item in scope_items))

        first_error: str | None = replay_errors[0] if replay_errors else None
        for item, result, err in outcomes:
            if result is not None:
                await self.score_repo.create(
                    run_id=run_id,
                    conversation_id=item.conversation_id,
                    turn_index=item.turn_index,
                    scores=result.scores,
                    raw_judge_output=result.raw_output,
                    saved_conversation_id=item.saved_conversation_id,
                    replayed_messages=item.replayed_messages,
                )
            elif first_error is None:
                first_error = err

        await self.run_repo.update(
            run_id,
            status="completed",
            error_message=first_error,
        )
        logger.info(
            "Evaluation run %s finished (scores=%d, error=%s)",
            run_id,
            len(scope_items),
            first_error or "none",
        )

        if self.webhook_service:
            await self.webhook_service.fire_event(
                org_id=run.organization_id,
                event="evaluation.run.completed",
                data={
                    "run_id": str(run_id),
                    "agent_id": str(run.agent_id) if run.agent_id else None,
                    "status": "completed",
                    "score_count": len(scope_items),
                    "error": first_error,
                },
            )
