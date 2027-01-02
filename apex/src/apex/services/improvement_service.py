"""Fix suggester: turn a weak-spot cluster into a draft prompt fix, missing topics and checks."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from uuid import UUID

from apex.core.error_safety import safe_error_message
from apex.core.exceptions import BadGatewayError, NotFoundError, ValidationError
from apex.ml.evaluation.judge import JudgeConfig, create_judge_model
from apex.repositories.connection_repository import ConnectionRepository
from apex.repositories.evaluation_repository import EvaluationScoreRepository
from apex.runtime import ChatMessage
from apex.runtime.contract import AgentRuntime
from apex.services.agent_overlay import TARGET_DRAFT
from apex.services.agent_service import AgentService
from apex.services.check_gate import GateThresholds
from apex.services.check_service import CheckService
from apex.services.connection_keys import guard_model_url, resolve_connection_key
from apex.services.evaluation_catalog_service import EvaluationCatalogService, suite_saved_ids
from apex.services.improvement_prompt import (
    MAX_INSTRUCTIONS_CHARS,
    FixSuggestion,
    WeakItem,
    build_prompt,
    parse_suggestion,
    theme_of,
)
from apex.services.run_on_change import RunOnChange

logger = logging.getLogger(__name__)

SUITE_PREFIX = "Weak spot: "
_MAX_TEMPERATURE = 0.2
_MAX_OUTPUT_TOKENS = 3000


@dataclass(frozen=True)
class Improvement:
    suggestion: FixSuggestion
    draft_written: bool
    suite_id: UUID
    check_id: UUID | None
    based_on_draft: bool = False


class ImprovementService:
    def __init__(
        self,
        score_repo: EvaluationScoreRepository,
        catalog: EvaluationCatalogService,
        agents: AgentService,
        checks: CheckService,
        run_on_change: RunOnChange,
        connection_repo: ConnectionRepository,
        runtime: AgentRuntime,
    ) -> None:
        self.score_repo = score_repo
        self.catalog = catalog
        self.agents = agents
        self.checks = checks
        self.run_on_change = run_on_change
        self.connection_repo = connection_repo
        self.runtime = runtime

    async def _judge(self, org_id: UUID, judge_config_id: UUID | None) -> tuple[dict, UUID]:
        """Snapshot and id of the requested judge config, else the org's first."""
        if judge_config_id is None:
            configs = await self.catalog.judge_repo.get_by_organization(org_id, limit=1)
            if not configs:
                raise ValidationError("Create a judge config first; the fix suggester uses the org's judge model")
            judge_config_id = configs[0].id
        snapshot = await self.catalog.resolve_judge_snapshot(org_id, judge_config_id, None, None, None, False)
        return snapshot, judge_config_id

    async def _ask(self, org_id: UUID, snapshot: dict, prompt: str) -> str:
        """One call to the judge model; any failure is a 502 with a client-safe message."""
        try:
            config = JudgeConfig.from_snapshot(snapshot)
            conn = None
            if config.connection_id:
                conn = await self.connection_repo.get_for_org(UUID(config.connection_id), org_id)
            if conn is not None:
                config.api_key = resolve_connection_key(conn)
            guard_model_url(config.provider, conn.connection_type if conn else None, config.base_url)
            async with self.runtime.client(create_judge_model(config)) as client:
                result = await client.complete(
                    [ChatMessage(role="user", content=prompt)],
                    temperature=_MAX_TEMPERATURE,
                    max_tokens=_MAX_OUTPUT_TOKENS,
                )
        except Exception as exc:
            logger.warning("Fix suggester model call failed: %s: %s", type(exc).__name__, safe_error_message(exc))
            raise BadGatewayError(f"The judge model call failed: {safe_error_message(exc)}")
        return result.text

    async def _weak_spot_suite(
        self, org_id: UUID, agent_id: UUID, theme: str, saved_ids: list[UUID]
    ):
        name = (SUITE_PREFIX + theme)[:255]
        existing = next(
            (s for s in await self.catalog.suite_repo.list_for_agent(org_id, agent_id) if s.name == name),
            None,
        )
        if existing is None:
            return await self.catalog.create_suite(
                org_id, name, agent_id, list(dict.fromkeys(saved_ids)), commit=False
            )
        merged = list(dict.fromkeys([*suite_saved_ids(existing), *saved_ids]))
        return await self.catalog.update_suite(
            existing.id, org_id, {"saved_conversation_ids": merged}, commit=False
        )

    async def suggest(
        self,
        org_id: UUID,
        agent_id: UUID,
        score_ids: list[UUID],
        judge_config_id: UUID | None = None,
        theme: str | None = None,
    ) -> Improvement:
        """Ask the judge model for a fix. Nothing is written until the answer has parsed; then only
        the draft (never live config), the weak-spot suite and the checks, all in the request's
        transaction (the session commits once at the end, so a failing step leaves nothing behind).
        An existing draft is the base of the suggestion, so a colleague's unshipped edits are kept."""
        ids = list(dict.fromkeys(score_ids))
        live = await self.agents.get_live_config(agent_id, org_id)
        if live is None:
            raise NotFoundError("Agent not found")
        rows = await self.score_repo.list_for_improvement(org_id, agent_id, ids)
        if len(rows) != len(ids):
            raise NotFoundError("Score not found")
        snapshot, judge_config_id = await self._judge(org_id, judge_config_id)
        existing = await self.agents.get_draft(agent_id, org_id)
        based_on_draft = existing is not None
        base = (existing or live).get("system_message")

        items = [
            WeakItem(conv.label, conv.messages or [], score.raw_judge_output, score.human_comment)
            for score, conv in rows
        ]
        suggestion = parse_suggestion(
            await self._ask(org_id, snapshot, build_prompt(base, items))
        )

        if suggestion.changes_prompt and len(base or "") > MAX_INSTRUCTIONS_CHARS:
            raise ValidationError(
                f"The agent's instructions are longer than {MAX_INSTRUCTIONS_CHARS} characters, "
                "too long for the fix suggester to rewrite safely; shorten them first"
            )

        if theme is None:
            theme = theme_of(items[0].messages)
        suite = await self._weak_spot_suite(
            org_id, agent_id, theme.strip()[:120], [conv.id for _, conv in rows]
        )
        check_id = None
        if suggestion.changes_prompt:
            existing = await self.agents.get_draft(agent_id, org_id)  # re-read: the model call took a while
            try:
                await self.agents.put_draft(
                    agent_id, org_id, {**(existing or {}), "system_message": suggestion.instructions}
                )
            except ValueError as exc:
                raise ValidationError(str(exc))
            await self.run_on_change.draft_saved(agent_id, org_id)
            if not suite.run_on_change:
                check = await self.checks.start_check(
                    suite.id, org_id, TARGET_DRAFT, GateThresholds(),
                    judge_snapshot=snapshot, judge_config_id=judge_config_id,
                )
                check_id = check.id
        return Improvement(suggestion, suggestion.changes_prompt, suite.id, check_id, based_on_draft)
