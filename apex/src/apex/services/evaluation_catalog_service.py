"""Evaluation catalog: judge configs, saved conversations, test suites, run/score reads."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from apex.core.exceptions import NotFoundError, ValidationError
from apex.ml.evaluation.judge import DEFAULT_JUDGE_PROMPT_TEMPLATE
from apex.models.evaluation import (
    EvaluationJudgeConfig,
    EvaluationRun,
    EvaluationScore,
    SavedConversation,
    TestSuite,
)
from apex.models.model_ref import ModelRef
from apex.repositories.evaluation_repository import (
    EvaluationJudgeConfigRepository,
    EvaluationRunRepository,
    EvaluationScoreRepository,
    SavedConversationRepository,
    TestSuiteRepository,
)
from apex.repositories.agent_repository import AgentRepository
from apex.repositories.model_ref_repository import ModelRefRepository

RUN_SCOPE_TYPES = ("single", "batch", "conversation")
MODEL_REF_NOT_OWNED = "Model ref not found or does not belong to your organization"


@dataclass(frozen=True)
class CompareRow:
    saved_conversation_id: UUID
    label: str
    baseline: float | None
    new: float | None


def build_judge_snapshot(model_ref: ModelRef) -> dict[str, Any]:
    """judge_config_snapshot dict from a ModelRef (connection loaded)."""
    conn = model_ref.connection
    prov = (conn.provider or "openai").lower()
    snap: dict[str, Any] = {
        "model": model_ref.runtime_id,
        "provider": prov,
        "prompt_template": None,
        "rubric": None,
        "api_key_env_var": conn.api_key_env_var,
        "connection_id": str(conn.id),
        "base_url": conn.base_url,
    }
    if prov == "azure_openai":
        cfg = conn.config or {}
        if cfg.get("api_version"):
            snap["api_version"] = cfg["api_version"]
    return snap


def aggregate_trends(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Mean score per (date, agent) over the dimension means of each row."""
    groups: dict[tuple, dict[str, Any]] = defaultdict(
        lambda: {"score_means": [], "agent_name": None}
    )
    for row in rows:
        key = (row["date"], row["agent_id"])
        scores = row["scores"]
        if scores:
            groups[key]["score_means"].append(
                sum(float(v) for v in scores.values()) / len(scores)
            )
        if groups[key]["agent_name"] is None:
            groups[key]["agent_name"] = row["agent_name"]
    return [
        {
            "date": date,
            "agent_id": agent_id,
            "agent_name": val["agent_name"],
            "avg_score": round(sum(val["score_means"]) / len(val["score_means"]), 2),
            "score_count": len(val["score_means"]),
        }
        for (date, agent_id), val in sorted(groups.items())
        if val["score_means"]
    ]


def average_score(scores: dict[str, Any]) -> float:
    vals = [float(v) for v in scores.values() if isinstance(v, (int, float))]
    return sum(vals) / len(vals) if vals else 0.0


def _delta(new: float | None, baseline: float | None) -> float | None:
    return round(new - baseline, 2) if new is not None and baseline is not None else None


def overall_scores(rows: list[CompareRow]) -> tuple[float | None, float | None, float | None]:
    """(baseline_overall, new_overall, delta) over rows that have both scores.

    Averages the per-item values as the API shows them (rounded to 2 places), as the old route did.
    """
    scored = [r for r in rows if r.baseline is not None and r.new is not None]
    if not scored:
        return None, None, None
    baseline = round(sum(round(r.baseline or 0.0, 2) for r in scored) / len(scored), 2)
    new = round(sum(round(r.new or 0.0, 2) for r in scored) / len(scored), 2)
    return baseline, new, _delta(new, baseline)


def row_delta(row: CompareRow) -> float | None:
    return _delta(row.new, row.baseline)


def suite_saved_ids(suite: TestSuite) -> list[UUID]:
    return [UUID(s) if isinstance(s, str) else s for s in (suite.saved_conversation_ids or [])]


class EvaluationCatalogService:
    """Org-scoped CRUD and read logic behind the evaluation routes."""

    def __init__(
        self,
        judge_repo: EvaluationJudgeConfigRepository,
        saved_repo: SavedConversationRepository,
        suite_repo: TestSuiteRepository,
        run_repo: EvaluationRunRepository,
        score_repo: EvaluationScoreRepository,
        model_ref_repo: ModelRefRepository,
        agent_repo: AgentRepository,
    ) -> None:
        self.judge_repo = judge_repo
        self.saved_repo = saved_repo
        self.suite_repo = suite_repo
        self.run_repo = run_repo
        self.score_repo = score_repo
        self.model_ref_repo = model_ref_repo
        self.agent_repo = agent_repo

    # --- Judge configs ---

    async def list_judge_configs(
        self, org_id: UUID, skip: int, limit: int
    ) -> tuple[list[EvaluationJudgeConfig], int]:
        configs = await self.judge_repo.get_by_organization(
            organization_id=org_id, skip=skip, limit=limit
        )
        return list(configs), await self.judge_repo.count_by_organization(org_id)

    async def get_judge_config(self, config_id: UUID, org_id: UUID) -> EvaluationJudgeConfig:
        config = await self.judge_repo.get_by_id_and_organization(config_id, org_id)
        if not config:
            raise NotFoundError("Judge config not found")
        return config

    async def _require_model_ref(self, model_ref_id: UUID, org_id: UUID) -> None:
        if not await self.model_ref_repo.get_for_org(model_ref_id, org_id):
            raise ValidationError(MODEL_REF_NOT_OWNED)

    async def create_judge_config(
        self,
        org_id: UUID,
        name: str,
        prompt_template: str,
        rubric: Any,
        model_ref_id: UUID,
    ) -> EvaluationJudgeConfig:
        await self._require_model_ref(model_ref_id, org_id)
        return await self.judge_repo.create(
            name=name,
            prompt_template=prompt_template,
            rubric=rubric,
            model_ref_id=model_ref_id,
            organization_id=org_id,
        )

    async def update_judge_config(
        self, config_id: UUID, org_id: UUID, changes: dict[str, Any]
    ) -> EvaluationJudgeConfig:
        await self.get_judge_config(config_id, org_id)
        if changes.get("model_ref_id") is not None:
            await self._require_model_ref(changes["model_ref_id"], org_id)
        config = await self.judge_repo.update(config_id, **changes)
        if config is None:
            raise NotFoundError("Judge config not found")
        return config

    async def delete_judge_config(self, config_id: UUID, org_id: UUID) -> None:
        await self.get_judge_config(config_id, org_id)
        await self.judge_repo.delete(config_id)

    # --- Saved conversations ---

    async def list_saved_conversations(
        self, org_id: UUID, skip: int, limit: int
    ) -> tuple[list[SavedConversation], int]:
        items = await self.saved_repo.list_by_organization(
            organization_id=org_id, skip=skip, limit=limit
        )
        return list(items), await self.saved_repo.count_by_organization(org_id)

    async def get_saved_conversation(self, saved_id: UUID, org_id: UUID) -> SavedConversation:
        saved = await self.saved_repo.get_by_id_and_organization(saved_id, org_id)
        if not saved:
            raise NotFoundError("Saved conversation not found")
        return saved

    async def require_agent(self, agent_id: UUID | None, org_id: UUID) -> None:
        if agent_id is None:
            return
        agent = await self.agent_repo.get(agent_id)
        if agent is None or agent.organization_id != org_id:
            raise NotFoundError("Agent not found")

    async def _require_saved_conversations(self, saved_ids: list[UUID], org_id: UUID) -> None:
        for saved_id in set(saved_ids):
            await self.get_saved_conversation(saved_id, org_id)

    async def save_conversation(
        self,
        org_id: UUID,
        user_id: UUID,
        conversation_id: UUID,
        label: str | None,
        agent_id: UUID | None,
        state: Any,
    ) -> SavedConversation:
        if not state:
            raise ValidationError(
                "Conversation not found or no longer available; save from Test Agent while the conversation is active"
            )
        await self.require_agent(agent_id, org_id)
        return await self.saved_repo.create(
            organization_id=org_id,
            conversation_id=conversation_id,
            user_id=user_id,
            label=label,
            agent_id=agent_id,
            messages=state.messages,
        )

    async def delete_saved_conversation(self, saved_id: UUID, org_id: UUID) -> None:
        await self.get_saved_conversation(saved_id, org_id)
        await self.saved_repo.delete(saved_id)

    # --- Run creation helpers ---

    async def validate_run_scope(
        self, org_id: UUID, scope_type: str, scope_payload: dict[str, Any]
    ) -> None:
        if scope_type not in RUN_SCOPE_TYPES:
            raise ValidationError("scope_type must be 'single', 'batch', or 'conversation'")
        saved_conv_id = scope_payload.get("saved_conversation_id")
        if saved_conv_id is None:
            return
        try:
            sid = UUID(saved_conv_id) if isinstance(saved_conv_id, str) else saved_conv_id
        except (TypeError, ValueError):
            raise ValidationError("Invalid saved_conversation_id")
        saved = await self.saved_repo.get_by_id_and_organization(sid, org_id)
        if not saved:
            raise NotFoundError("Saved conversation not found or not in this organization")
        if not saved.messages:
            raise ValidationError(
                "Saved conversation has no message snapshot; save it again from Test Agent"
            )

    async def resolve_judge_snapshot(
        self,
        org_id: UUID,
        judge_config_id: UUID | None,
        inline_model_ref_id: UUID | None,
        inline_prompt_template: str | None,
        inline_rubric: Any,
        has_inline: bool,
    ) -> dict[str, Any]:
        """Snapshot for the run; exactly one of judge_config_id / inline config is required."""
        if judge_config_id is not None and has_inline:
            raise ValidationError("Provide either judge_config_id or inline_judge_config, not both")
        if judge_config_id is None and not has_inline:
            raise ValidationError(
                "Must provide judge_config_id or inline_judge_config; evaluation requires explicit judge configuration"
            )

        if judge_config_id is not None:
            config = await self.judge_repo.get_by_id_and_organization(judge_config_id, org_id)
            if not config:
                raise ValidationError(f"Judge config {judge_config_id} not found")
            model_ref = await self.model_ref_repo.get_for_org(config.model_ref_id, org_id)
            if not model_ref or not model_ref.connection:
                raise ValidationError("Judge config model ref or connection not found")
            snapshot = build_judge_snapshot(model_ref)
            snapshot["prompt_template"] = config.prompt_template
            snapshot["rubric"] = config.rubric
            return snapshot

        if inline_model_ref_id is None:
            raise ValidationError(
                "inline_judge_config must include model_ref_id; evaluation requires explicit judge model"
            )
        model_ref = await self.model_ref_repo.get_for_org(inline_model_ref_id, org_id)
        if not model_ref or not model_ref.connection:
            raise ValidationError("Inline model_ref_id not found")
        snapshot = build_judge_snapshot(model_ref)
        snapshot["prompt_template"] = inline_prompt_template or DEFAULT_JUDGE_PROMPT_TEMPLATE
        snapshot["rubric"] = inline_rubric
        return snapshot

    async def link_run_to_suite(self, run_id: UUID, suite_id: UUID) -> None:
        await self.run_repo.update(run_id, test_suite_id=suite_id)

    async def commit(self) -> None:
        await self.suite_repo.session.commit()

    # --- Runs and scores ---

    async def get_run(self, run_id: UUID, org_id: UUID) -> EvaluationRun:
        run = await self.run_repo.get(run_id)
        if not run or run.organization_id != org_id:
            raise NotFoundError("Evaluation run not found")
        return run

    async def score_count(self, run_id: UUID) -> int:
        return await self.score_repo.count_by_run_id(run_id)

    async def list_scores(
        self, run_id: UUID, skip: int, limit: int
    ) -> tuple[list[EvaluationScore], int]:
        total = await self.score_repo.count_by_run_id(run_id)
        scores = await self.score_repo.list_by_run_id(run_id, skip=skip, limit=limit)
        return list(scores), total

    async def submit_human_score(
        self, run_id: UUID, score_id: UUID, score: Any, comment: str | None
    ) -> EvaluationScore:
        result = await self.score_repo.set_human_review(
            score_id=score_id, run_id=run_id, human_score=score, human_comment=comment
        )
        if not result:
            raise NotFoundError("Evaluation score not found for this run")
        return result

    async def list_runs(
        self,
        org_id: UUID,
        status: str | None,
        created_after: datetime | None,
        created_before: datetime | None,
        skip: int,
        limit: int,
    ) -> tuple[list[tuple[EvaluationRun, int]], int]:
        runs = await self.run_repo.list_by_organization(
            organization_id=org_id,
            status=status,
            created_after=created_after,
            created_before=created_before,
            skip=skip,
            limit=limit,
        )
        total = await self.run_repo.count_by_organization(
            organization_id=org_id,
            status=status,
            created_after=created_after,
            created_before=created_before,
        )
        return [(r, await self.score_repo.count_by_run_id(r.id)) for r in runs], total

    async def score_trends(self, org_id: UUID, days: int) -> list[dict[str, Any]]:
        return aggregate_trends(await self.score_repo.get_score_trends(org_id, days=days))

    # --- Test suites ---

    async def list_suites(
        self, org_id: UUID, skip: int, limit: int
    ) -> tuple[list[TestSuite], int]:
        items = await self.suite_repo.list_by_organization(org_id, skip=skip, limit=limit)
        return list(items), await self.suite_repo.count_by_organization(org_id)

    async def get_suite(self, suite_id: UUID, org_id: UUID) -> TestSuite:
        suite = await self.suite_repo.get_by_id_and_organization(suite_id, org_id)
        if not suite:
            raise NotFoundError("Test suite not found")
        return suite

    async def create_suite(
        self,
        org_id: UUID,
        name: str,
        agent_id: UUID | None,
        saved_ids: list[UUID],
        run_on_change: bool = False,
        commit: bool = True,
    ) -> TestSuite:
        await self.require_agent(agent_id, org_id)
        await self._require_saved_conversations(saved_ids, org_id)
        suite = await self.suite_repo.create(
            name=name,
            organization_id=org_id,
            agent_id=agent_id,
            saved_conversation_ids=[str(s) for s in saved_ids],
            run_on_change=run_on_change,
        )
        if commit:
            await self.commit()
        return suite

    async def update_suite(
        self, suite_id: UUID, org_id: UUID, changes: dict[str, Any], commit: bool = True
    ) -> TestSuite:
        await self.get_suite(suite_id, org_id)
        await self.require_agent(changes.get("agent_id"), org_id)
        await self._require_saved_conversations(changes.get("saved_conversation_ids") or [], org_id)
        if changes.get("saved_conversation_ids") is not None:
            changes = {
                **changes,
                "saved_conversation_ids": [str(s) for s in changes["saved_conversation_ids"]],
            }
        updated = await self.suite_repo.update(suite_id, **changes)
        if updated is None:
            raise NotFoundError("Test suite not found")
        if commit:
            await self.commit()
        return updated

    async def delete_suite(self, suite_id: UUID, org_id: UUID) -> None:
        await self.get_suite(suite_id, org_id)
        await self.suite_repo.delete(suite_id)
        await self.commit()

    async def get_runnable_suite(self, suite_id: UUID, org_id: UUID) -> TestSuite:
        suite = await self.get_suite(suite_id, org_id)
        if not suite.saved_conversation_ids:
            raise ValidationError("Test suite has no conversations")
        return suite

    async def list_suite_runs(
        self, suite_id: UUID, org_id: UUID
    ) -> list[tuple[EvaluationRun, int]]:
        await self.get_suite(suite_id, org_id)
        runs = await self.run_repo.list_by_test_suite(suite_id, org_id)
        return [(r, await self.score_repo.count_by_run_id(r.id)) for r in runs]

    async def compare_suite_runs(
        self, suite_id: UUID, org_id: UUID, new_run_id: UUID, baseline_run_id: UUID
    ) -> list[CompareRow]:
        suite = await self.get_suite(suite_id, org_id)
        saved_ids = suite_saved_ids(suite)
        all_scores = await self.score_repo.list_by_run_ids_and_saved_conv(
            [new_run_id, baseline_run_id], saved_ids
        )
        by_run_conv = {
            (str(s.run_id), str(s.saved_conversation_id)): average_score(s.scores)
            for s in all_scores
            if s.saved_conversation_id
        }
        rows = []
        for saved_id in saved_ids:
            saved = await self.saved_repo.get_by_id_and_organization(saved_id, org_id)
            rows.append(
                CompareRow(
                    saved_conversation_id=saved_id,
                    label=saved.label if saved else str(saved_id)[:8],
                    baseline=by_run_conv.get((str(baseline_run_id), str(saved_id))),
                    new=by_run_conv.get((str(new_run_id), str(saved_id))),
                )
            )
        return rows
