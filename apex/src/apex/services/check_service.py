"""Checks: start the target and baseline runs of a suite, read the gate, announce completion."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass
from typing import Any
from uuid import UUID

from apex.core.exceptions import NotFoundError, ValidationError
from apex.models.evaluation import EvaluationCheck, EvaluationRun, TestSuite
from apex.repositories.evaluation_repository import EvaluationCheckRepository
from apex.services.agent_overlay import TARGET_LIVE, AgentConfigResolver
from apex.services.check_gate import GateResult, GateThresholds, evaluate_gate
from apex.services.evaluation_catalog_service import (
    CompareRow,
    EvaluationCatalogService,
    row_delta,
)
from apex.services.evaluation_service import EvaluationService
from apex.services.replay_service import last_assistant_text
from apex.services.webhook_service import WebhookService

logger = logging.getLogger(__name__)

CHECK_COMPLETED_EVENT = "check.completed"
_FINISHED = ("completed", "failed")

RunEnqueuer = Callable[[UUID, UUID], Awaitable[None]]


@dataclass(frozen=True)
class ItemReport:
    saved_conversation_id: UUID
    label: str
    baseline: float | None
    new: float | None
    delta: float | None
    baseline_answer: str | None
    new_answer: str | None
    regressed: bool
    errored: bool
    error: str | None = None


@dataclass(frozen=True)
class CheckReport:
    check: EvaluationCheck
    status: str
    error: str | None
    gate: GateResult | None
    items: tuple[ItemReport, ...]

    @property
    def passed(self) -> bool | None:
        if self.gate is not None:
            return self.gate.passed
        return False if self.status == "failed" else None


def check_status(run_statuses: Sequence[str]) -> str:
    """``failed`` when any run failed, ``completed`` when all finished, else ``running``."""
    if "failed" in run_statuses:
        return "failed"
    return "completed" if all(s == "completed" for s in run_statuses) else "running"


def thresholds_of(check: EvaluationCheck) -> GateThresholds:
    return GateThresholds(**check.thresholds)


def completed_event_data(report: CheckReport) -> dict[str, Any]:
    gate = report.gate
    return {
        "check_id": str(report.check.id),
        "suite_id": str(report.check.test_suite_id),
        "agent_id": str(report.check.agent_id) if report.check.agent_id else None,
        "target": report.check.target,
        "status": report.status,
        "passed": report.passed,
        "baseline_overall": gate.baseline_overall if gate else None,
        "new_overall": gate.new_overall if gate else None,
        "delta": gate.delta if gate else None,
        "regressed_items": len(gate.regressed) if gate else 0,
        "errored_items": len(gate.errored_items) if gate else 0,
        "reasons": list(gate.reasons) if gate else [report.error] if report.error else [],
    }


class CheckService:
    def __init__(
        self,
        check_repo: EvaluationCheckRepository,
        catalog: EvaluationCatalogService,
        resolver: AgentConfigResolver,
        eval_svc: EvaluationService,
        enqueue_run: RunEnqueuer,
        webhooks: WebhookService | None = None,
    ) -> None:
        self.check_repo = check_repo
        self.catalog = catalog
        self.resolver = resolver
        self.eval_svc = eval_svc
        self.enqueue_run = enqueue_run
        self.webhooks = webhooks

    async def _start_run(
        self,
        suite: TestSuite,
        target: str,
        judge_source: EvaluationRun | None,
        snapshot: dict[str, Any] | None,
        judge_config_id: UUID | None,
    ) -> EvaluationRun:
        """One replay run of the suite; the judge is the explicit snapshot or that of ``judge_source``."""
        if suite.agent_id is None:
            raise ValidationError("Test suite has no agent to run; set one first")
        if snapshot is None:
            if judge_source is None:
                raise ValidationError(
                    "No judge to reuse: run the suite once or pass a judge config"
                )
            snapshot, judge_config_id = judge_source.judge_config_snapshot, judge_source.judge_config_id
        org_id = suite.organization_id
        version = (await self.resolver.resolve(suite.agent_id, org_id, target)).version_number
        run = await self.eval_svc.create_run(
            name=f"{suite.name} — {target}",
            scope_type="batch",
            scope_payload={
                "items": [{"saved_conversation_id": str(s)} for s in suite.saved_conversation_ids]
            },
            judge_config_snapshot=snapshot,
            organization_id=org_id,
            agent_id=suite.agent_id,
            judge_config_id=judge_config_id,
            target=target,
            agent_version_number=version,
        )
        await self.catalog.link_run_to_suite(run.id, suite.id)
        await self.enqueue_run(run.id, org_id)
        return run

    async def _latest_suite_run(self, suite: TestSuite) -> EvaluationRun | None:
        runs = await self.catalog.run_repo.list_by_test_suite(suite.id, suite.organization_id, limit=1)
        return runs[0] if runs else None

    async def _baseline(self, suite: TestSuite, baseline_run_id: UUID) -> EvaluationRun:
        run = await self.catalog.get_run(baseline_run_id, suite.organization_id)
        if run.test_suite_id != suite.id:
            raise ValidationError("baseline_run_id is not a run of this suite")
        return run

    async def start_check(
        self,
        suite_id: UUID,
        org_id: UUID,
        target: str,
        thresholds: GateThresholds,
        baseline_run_id: UUID | None = None,
        judge_snapshot: dict[str, Any] | None = None,
        judge_config_id: UUID | None = None,
    ) -> EvaluationCheck:
        """Start the target run and, without ``baseline_run_id``, a fresh ``live`` run with the
        same judge, so both sides are replayed now. Without an explicit judge the baseline run's
        (or the suite's latest run's) judge is reused."""
        suite = await self.catalog.get_runnable_suite(suite_id, org_id)
        baseline = await self._baseline(suite, baseline_run_id) if baseline_run_id else None
        source = baseline or await self._latest_suite_run(suite)
        target_run = await self._start_run(suite, target, source, judge_snapshot, judge_config_id)
        if baseline is None:
            baseline = await self._start_run(
                suite, TARGET_LIVE, source, judge_snapshot, judge_config_id
            )
        return await self.check_repo.create(
            organization_id=org_id,
            test_suite_id=suite.id,
            agent_id=suite.agent_id,
            target=target,
            target_run_id=target_run.id,
            baseline_run_id=baseline.id,
            thresholds=asdict(thresholds),
        )

    async def start_suite_run(self, suite_id: UUID, org_id: UUID, target: str) -> EvaluationRun:
        """A plain run of the suite against ``target``, judged like its latest run."""
        suite = await self.catalog.get_runnable_suite(suite_id, org_id)
        return await self._start_run(suite, target, await self._latest_suite_run(suite), None, None)

    async def get_check(self, check_id: UUID, org_id: UUID) -> EvaluationCheck:
        check = await self.check_repo.get_by_id_and_organization(check_id, org_id)
        if check is None:
            raise NotFoundError("Check not found")
        return check

    async def _answers(
        self, check: EvaluationCheck, saved_ids: list[UUID]
    ) -> dict[tuple[UUID, UUID], str | None]:
        """Final answer per (run, saved conversation); a run that did not replay (``saved``)
        shows the saved conversation's own answer."""
        scores = await self.catalog.score_repo.list_by_run_ids_and_saved_conv(
            [check.target_run_id, check.baseline_run_id], saved_ids
        )
        answers: dict[tuple[UUID, UUID], str | None] = {}
        for score in scores:
            if score.saved_conversation_id is None:
                continue
            messages = score.replayed_messages
            if messages is None:
                saved = await self.catalog.saved_repo.get(score.saved_conversation_id)
                messages = saved.messages if saved else None
            answers[(score.run_id, score.saved_conversation_id)] = last_assistant_text(messages)
        return answers

    def _items(
        self,
        check: EvaluationCheck,
        rows: list[CompareRow],
        gate: GateResult,
        answers: dict[tuple[UUID, UUID], str | None],
        run_errors: tuple[str | None, str | None],
    ) -> tuple[ItemReport, ...]:
        """``run_errors`` is (target run, baseline run): a run records the first error it met, so an
        item without a score shows the error of the side that lacks the score."""
        regressed, errored = set(gate.regressed), set(gate.errored_items)
        target_error, baseline_error = run_errors
        return tuple(
            ItemReport(
                saved_conversation_id=r.saved_conversation_id,
                label=r.label,
                baseline=r.baseline,
                new=r.new,
                delta=row_delta(r),
                baseline_answer=answers.get((check.baseline_run_id, r.saved_conversation_id)),
                new_answer=answers.get((check.target_run_id, r.saved_conversation_id)),
                regressed=r.saved_conversation_id in regressed,
                errored=r.saved_conversation_id in errored,
                error=(target_error if r.new is None else baseline_error)
                if r.saved_conversation_id in errored
                else None,
            )
            for r in rows
        )

    async def report(self, check: EvaluationCheck) -> CheckReport:
        target_run = await self.catalog.run_repo.get(check.target_run_id)
        baseline_run = await self.catalog.run_repo.get(check.baseline_run_id)
        runs = [r for r in (target_run, baseline_run) if r is not None]
        if len(runs) < 2:
            return CheckReport(check, "failed", "A run of this check was deleted", None, ())
        status = check_status([r.status for r in runs])
        if status != "completed":
            error = next((r.error_message for r in runs if r.status == "failed"), None)
            return CheckReport(check, status, error, None, ())
        rows = await self.catalog.compare_suite_runs(
            check.test_suite_id, check.organization_id, check.target_run_id, check.baseline_run_id
        )
        gate = evaluate_gate(rows, thresholds_of(check))
        answers = await self._answers(check, [r.saved_conversation_id for r in rows])
        run_errors = (target_run.error_message, baseline_run.error_message)
        items = self._items(check, rows, gate, answers, run_errors)
        return CheckReport(check, status, None, gate, items)

    async def finalize_for_run(self, run_id: UUID) -> None:
        """After a run ends: complete the checks it belongs to whose runs have all finished, and
        announce each once (``check.completed``)."""
        for check in await self.check_repo.list_open_for_run(run_id):
            report = await self.report(check)
            if report.status not in _FINISHED:
                continue
            if not await self.check_repo.claim_completion(check.id, bool(report.passed)):
                continue
            logger.info("Check %s finished: passed=%s", check.id, report.passed)
            if self.webhooks:
                await self.webhooks.fire_event(
                    org_id=check.organization_id,
                    event=CHECK_COMPLETED_EVENT,
                    data=completed_event_data(report),
                )

    async def run_on_change(
        self, suite_id: UUID, org_id: UUID, target: str, check: bool
    ) -> None:
        """Job body of a change trigger: a draft gets a check, a knowledge change a plain run."""
        if check:
            await self.start_check(suite_id, org_id, target, GateThresholds())
        else:
            await self.start_suite_run(suite_id, org_id, target)
