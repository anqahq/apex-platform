"""Evaluation run and score API endpoints (Phase 1.7)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import get_current_principal, require_any_permission
from apex.api.v1.agent_providers import AgentEditor
from apex.api.v1.evaluation_providers import (
    CatalogDep,
    CheckServiceDep,
    EvaluationServiceDep,
    ResolverDep,
    OrgId,
    OwnedRun,
    RequiredStore,
    WeakSpotServiceDep,
)
from apex.api.v1.mappers import (
    judge_config_to_response,
    run_to_detail,
    run_to_list_item,
    run_to_suite_item,
    saved_conversation_to_detail,
    saved_conversation_to_list_item,
    saved_conversation_to_response,
    score_to_response,
    suite_to_response,
)
from apex.api.v1.schemas.evaluation import (
    CheckCreated,
    CheckItem,
    CheckRequest,
    CheckResponse,
    CreateRunRequest,
    CreateRunResponse,
    HumanScoreRequest,
    JudgeConfigCreate,
    JudgeConfigResponse,
    JudgeConfigUpdate,
    ListJudgeConfigsResponse,
    ListRunsResponse,
    ListSavedConversationsResponse,
    ListScoresResponse,
    ListTestSuitesResponse,
    RunDetailResponse,
    RunSuiteRequest,
    SaveConversationRequest,
    SavedConversationResponse,
    ScoreResponse,
    ScoreTrendPoint,
    SuiteCompareItem,
    SuiteCompareResponse,
    SuiteRunListItem,
    TestSuiteCreate,
    TestSuiteResponse,
    TestSuiteUpdate,
    TrendsResponse,
    WeakSpotCluster,
    WeakSpotItem,
    WeakSpotResponse,
)
from apex.core.audit_actions import Action
from apex.core.exceptions import ValidationError
from apex.services.agent_overlay import TARGET_SAVED
from apex.core.database import get_db
from apex.jobs.enqueue import enqueue_evaluation_run
from apex.services.check_gate import GateThresholds
from apex.services.check_service import CheckReport, ItemReport
from apex.services.audit_logger import AuditLogger, get_audit_logger
from apex.services.evaluation_catalog_service import (
    CompareRow,
    overall_scores,
    row_delta,
)

router = APIRouter(prefix="/evaluation", tags=["evaluation"])
EvaluationReader = Annotated[dict, Depends(require_any_permission("evaluation:view", "evaluation:read", "agents:edit"))]


def _rounded(value: float | None) -> float | None:
    return round(value, 2) if value is not None else None


def _compare_item(row: CompareRow) -> SuiteCompareItem:
    return SuiteCompareItem(
        saved_conversation_id=str(row.saved_conversation_id),
        label=row.label,
        baseline_avg_score=_rounded(row.baseline),
        new_avg_score=_rounded(row.new),
        delta=row_delta(row),
    )


def _check_item(item: ItemReport) -> CheckItem:
    return CheckItem(
        saved_conversation_id=item.saved_conversation_id,
        label=item.label,
        baseline_avg_score=_rounded(item.baseline),
        new_avg_score=_rounded(item.new),
        delta=item.delta,
        baseline_answer=item.baseline_answer,
        new_answer=item.new_answer,
        regressed=item.regressed,
        errored=item.errored,
        error=item.error,
    )


def _check_response(report: CheckReport) -> CheckResponse:
    check, gate = report.check, report.gate
    items = [_check_item(i) for i in report.items]
    return CheckResponse(
        id=check.id,
        suite_id=check.test_suite_id,
        target=check.target,
        target_run_id=check.target_run_id,
        baseline_run_id=check.baseline_run_id,
        status=report.status,
        passed=report.passed,
        baseline_overall=gate.baseline_overall if gate else None,
        new_overall=gate.new_overall if gate else None,
        delta=gate.delta if gate else None,
        reasons=list(gate.reasons) if gate else [],
        error=report.error,
        items=items,
        regressed_items=[i for i in items if i.regressed],
        errored_items=[i for i in items if i.errored],
    )


# --- Judge configs (Plan A.1) ---


@router.get("/judge-configs", response_model=ListJudgeConfigsResponse)
async def list_judge_configs(
    _: EvaluationReader,
    org_id: OrgId,
    catalog: CatalogDep,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
):
    """List judge configs for the current organization (paginated)."""
    configs, total = await catalog.list_judge_configs(org_id, skip, limit)
    return ListJudgeConfigsResponse(
        items=[judge_config_to_response(c) for c in configs],
        total=total,
        skip=skip,
        limit=limit,
    )


@router.get("/judge-configs/{config_id}", response_model=JudgeConfigResponse)
async def get_judge_config(_: EvaluationReader, config_id: UUID, org_id: OrgId, catalog: CatalogDep):
    """Get a judge config by ID (must belong to your organization)."""
    return judge_config_to_response(await catalog.get_judge_config(config_id, org_id))


@router.post(
    "/judge-configs",
    response_model=JudgeConfigResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_judge_config(
    body: JudgeConfigCreate, org_id: OrgId, catalog: CatalogDep, _: AgentEditor
):
    """Create a judge config (model_ref_id must belong to your organization)."""
    config = await catalog.create_judge_config(
        org_id=org_id,
        name=body.name,
        prompt_template=body.prompt_template,
        rubric=body.rubric,
        model_ref_id=body.model_ref_id,
    )
    return judge_config_to_response(config)


@router.patch("/judge-configs/{config_id}", response_model=JudgeConfigResponse)
async def update_judge_config(
    config_id: UUID, body: JudgeConfigUpdate, org_id: OrgId, catalog: CatalogDep, _: AgentEditor
):
    """Update a judge config (partial; only provided fields are updated)."""
    config = await catalog.update_judge_config(
        config_id, org_id, body.model_dump(exclude_unset=True)
    )
    return judge_config_to_response(config)


@router.delete("/judge-configs/{config_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_judge_config(
    config_id: UUID, org_id: OrgId, catalog: CatalogDep, _: AgentEditor
):
    """Delete a judge config (must belong to your organization)."""
    await catalog.delete_judge_config(config_id, org_id)


# --- Saved conversations (Plan B.1) ---


@router.get("/saved-conversations", response_model=ListSavedConversationsResponse)
async def list_saved_conversations(
    _: EvaluationReader,
    org_id: OrgId,
    catalog: CatalogDep,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
):
    """List saved conversations for the current organization (paginated)."""
    items, total = await catalog.list_saved_conversations(org_id, skip, limit)
    return ListSavedConversationsResponse(
        items=[saved_conversation_to_list_item(s) for s in items],
        total=total,
        skip=skip,
        limit=limit,
    )


@router.get("/saved-conversations/{saved_id}", response_model=SavedConversationResponse)
async def get_saved_conversation(_: EvaluationReader, saved_id: UUID, org_id: OrgId, catalog: CatalogDep):
    """Get a saved conversation by ID (must belong to your organization)."""
    return saved_conversation_to_detail(await catalog.get_saved_conversation(saved_id, org_id))


@router.post(
    "/saved-conversations",
    response_model=SavedConversationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def persist_conversation(
    _: AgentEditor,
    body: SaveConversationRequest,
    store: RequiredStore,
    catalog: CatalogDep,
    org_id: OrgId,
    user_data: dict = Depends(get_current_principal),
):
    """
    Save a conversation for evaluation. The conversation must exist in conversation state for the
    current user (e.g. from Test Agent). user_id and organization_id are taken from auth.
    """
    user_id = UUID(user_data["sub"])
    state = await store.get(str(user_id), body.conversation_id)
    saved = await catalog.save_conversation(
        org_id=org_id,
        user_id=user_id,
        conversation_id=body.conversation_id,
        label=body.label,
        agent_id=body.agent_id,
        state=state,
    )
    return saved_conversation_to_response(saved)


@router.delete("/saved-conversations/{saved_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_saved_conversation(
    saved_id: UUID, org_id: OrgId, catalog: CatalogDep, _: AgentEditor
):
    """Delete a saved conversation (must belong to your organization)."""
    await catalog.delete_saved_conversation(saved_id, org_id)


# --- Runs and scores ---


@router.post("/runs", response_model=CreateRunResponse, status_code=status.HTTP_201_CREATED)
async def create_evaluation_run(
    body: CreateRunRequest,
    request: Request,
    org_id: OrgId,
    catalog: CatalogDep,
    svc: EvaluationServiceDep,
    user_data: AgentEditor,
    db: AsyncSession = Depends(get_db),
    audit: AuditLogger = Depends(get_audit_logger),
):
    """
    Create an evaluation run, enqueue it for the worker, and return run_id.
    Body: scope_type, scope_payload, and either judge_config_id or inline_judge_config (with model_ref_id required).
    """
    await catalog.require_agent(body.agent_id, org_id)
    await catalog.validate_run_scope(org_id, body.scope_type, body.scope_payload)
    inline = body.inline_judge_config
    judge_snapshot = await catalog.resolve_judge_snapshot(
        org_id,
        body.judge_config_id,
        inline.model_ref_id if inline else None,
        inline.prompt_template if inline else None,
        inline.rubric if inline else None,
        inline is not None,
    )
    run = await svc.create_run(
        name=body.name,
        scope_type=body.scope_type,
        scope_payload=body.scope_payload,
        judge_config_snapshot=judge_snapshot,
        organization_id=org_id,
        agent_id=body.agent_id,
        judge_config_id=body.judge_config_id,
    )
    await enqueue_evaluation_run(db, run.id, org_id)
    await audit.log(
        action=Action.EVAL_RUN_CREATED,
        resource_type="eval_run",
        resource_id=run.id,
        payload={"scope_type": body.scope_type, "agent_id": str(body.agent_id) if body.agent_id else None},
        principal=user_data,
        request=request,
    )
    return CreateRunResponse(run_id=run.id)


@router.get("/runs/{run_id}", response_model=RunDetailResponse)
async def get_evaluation_run(_: EvaluationReader, run: OwnedRun, catalog: CatalogDep):
    """Get run status and summary (e.g. score count)."""
    return run_to_detail(run, await catalog.score_count(run.id))


@router.get("/runs/{run_id}/scores", response_model=ListScoresResponse)
async def list_evaluation_scores(
    _: EvaluationReader, run: OwnedRun, catalog: CatalogDep, skip: int = 0, limit: int = 100
):
    """List scores for a run (paginated)."""
    scores, total = await catalog.list_scores(run.id, skip, limit)
    return ListScoresResponse(
        run_id=run.id,
        items=[score_to_response(s) for s in scores],
        total=total,
        skip=skip,
        limit=limit,
    )


@router.post(
    "/runs/{run_id}/scores/{score_id}/human",
    response_model=ScoreResponse,
    status_code=status.HTTP_200_OK,
)
async def submit_human_score(
    _: AgentEditor,
    run: OwnedRun,
    score_id: UUID,
    body: HumanScoreRequest,
    catalog: CatalogDep,
):
    """
    Record a human score and optional comment for a given evaluation score.
    The score must belong to the specified run; the run must belong to your organization.
    """
    score = await catalog.submit_human_score(run.id, score_id, body.score, body.comment)
    return score_to_response(score)


@router.get("/runs", response_model=ListRunsResponse)
async def list_evaluation_runs(
    _: EvaluationReader,
    org_id: OrgId,
    catalog: CatalogDep,
    run_status: str | None = Query(None, alias="status", description="Filter by run status"),
    created_after: datetime | None = None,
    created_before: datetime | None = None,
    skip: int = 0,
    limit: int = 100,
):
    """List evaluation runs (filter by time, status)."""
    runs, total = await catalog.list_runs(
        org_id, run_status, created_after, created_before, skip, limit
    )
    return ListRunsResponse(
        items=[run_to_list_item(run, count) for run, count in runs],
        total=total,
        skip=skip,
        limit=limit,
    )


@router.get("/trends", response_model=TrendsResponse)
async def get_score_trends(
    _: EvaluationReader,
    org_id: OrgId,
    catalog: CatalogDep,
    days: int = Query(30, ge=1, le=365, description="Lookback window in days"),
):
    """Daily average scores per agent for completed runs in the last N days."""
    points = await catalog.score_trends(org_id, days)
    return TrendsResponse(data_points=[ScoreTrendPoint(**p) for p in points])


# --- Test suites ---


@router.get("/test-suites", response_model=ListTestSuitesResponse)
async def list_test_suites(
    _: EvaluationReader,
    org_id: OrgId,
    catalog: CatalogDep,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
):
    items, total = await catalog.list_suites(org_id, skip, limit)
    return ListTestSuitesResponse(
        items=[suite_to_response(s) for s in items],
        total=total,
        skip=skip,
        limit=limit,
    )


@router.post("/test-suites", response_model=TestSuiteResponse, status_code=status.HTTP_201_CREATED)
async def create_test_suite(
    body: TestSuiteCreate, org_id: OrgId, catalog: CatalogDep, _: AgentEditor
):
    suite = await catalog.create_suite(
        org_id, body.name, body.agent_id, body.saved_conversation_ids, body.run_on_change
    )
    return suite_to_response(suite)


@router.get("/test-suites/{suite_id}", response_model=TestSuiteResponse)
async def get_test_suite(_: EvaluationReader, suite_id: UUID, org_id: OrgId, catalog: CatalogDep):
    return suite_to_response(await catalog.get_suite(suite_id, org_id))


@router.patch("/test-suites/{suite_id}", response_model=TestSuiteResponse)
async def update_test_suite(
    suite_id: UUID, body: TestSuiteUpdate, org_id: OrgId, catalog: CatalogDep, _: AgentEditor
):
    suite = await catalog.update_suite(suite_id, org_id, body.model_dump(exclude_unset=True))
    return suite_to_response(suite)


@router.delete("/test-suites/{suite_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_test_suite(suite_id: UUID, org_id: OrgId, catalog: CatalogDep, _: AgentEditor):
    await catalog.delete_suite(suite_id, org_id)


@router.post(
    "/test-suites/{suite_id}/run",
    response_model=CreateRunResponse,
    status_code=status.HTTP_201_CREATED,
)
async def run_test_suite(
    suite_id: UUID,
    body: RunSuiteRequest,
    org_id: OrgId,
    catalog: CatalogDep,
    svc: EvaluationServiceDep,
    resolver: ResolverDep,
    _: AgentEditor,
    db: AsyncSession = Depends(get_db),
):
    """Trigger a batch evaluation run for a test suite.

    ``target`` live, draft or version:N asks the agent again with that config and judges the new
    answers; ``saved`` re-judges the saved answers.
    """
    suite = await catalog.get_runnable_suite(suite_id, org_id)
    version_number: int | None = None
    if body.target != TARGET_SAVED:
        if suite.agent_id is None:
            raise ValidationError("Test suite has no agent to run; set one first")
        version_number = (await resolver.resolve(suite.agent_id, org_id, body.target)).version_number
    inline = body.inline_judge_config
    judge_snapshot = await catalog.resolve_judge_snapshot(
        org_id,
        body.judge_config_id,
        inline.model_ref_id if inline else None,
        inline.prompt_template if inline else None,
        inline.rubric if inline else None,
        inline is not None,
    )
    scope_payload = {
        "items": [{"saved_conversation_id": str(s)} for s in suite.saved_conversation_ids]
    }
    run = await svc.create_run(
        name=body.name or f"{suite.name} — run",
        scope_type="batch",
        scope_payload=scope_payload,
        judge_config_snapshot=judge_snapshot,
        organization_id=org_id,
        agent_id=suite.agent_id,
        judge_config_id=body.judge_config_id,
        target=body.target,
        agent_version_number=version_number,
    )
    await catalog.link_run_to_suite(run.id, suite_id)
    await enqueue_evaluation_run(db, run.id, org_id)
    await catalog.commit()
    return CreateRunResponse(run_id=run.id)


@router.get("/test-suites/{suite_id}/runs", response_model=list[SuiteRunListItem])
async def list_suite_runs(_: EvaluationReader, suite_id: UUID, org_id: OrgId, catalog: CatalogDep):
    runs = await catalog.list_suite_runs(suite_id, org_id)
    return [run_to_suite_item(run, count) for run, count in runs]


@router.get("/test-suites/{suite_id}/compare", response_model=SuiteCompareResponse)
async def compare_suite_runs(
    _: EvaluationReader,
    suite_id: UUID,
    org_id: OrgId,
    catalog: CatalogDep,
    new_run_id: UUID = Query(...),
    baseline_run_id: UUID = Query(...),
):
    """Compare scores between two runs of the same test suite."""
    rows = await catalog.compare_suite_runs(suite_id, org_id, new_run_id, baseline_run_id)
    baseline_overall, new_overall, overall_delta = overall_scores(rows)
    return SuiteCompareResponse(
        suite_id=str(suite_id),
        baseline_run_id=str(baseline_run_id),
        new_run_id=str(new_run_id),
        items=[_compare_item(r) for r in rows],
        baseline_overall=baseline_overall,
        new_overall=new_overall,
        overall_delta=overall_delta,
    )


# --- Checks (pass/fail gate) ---


@router.post(
    "/test-suites/{suite_id}/check",
    response_model=CheckCreated,
    status_code=status.HTTP_201_CREATED,
)
async def start_check(
    suite_id: UUID,
    body: CheckRequest,
    org_id: OrgId,
    catalog: CatalogDep,
    checks: CheckServiceDep,
    _: AgentEditor,
):
    """Replay the suite against ``target`` and against a baseline (a fresh live run unless
    ``baseline_run_id`` is given) with the same judge; read the verdict at GET /checks/{id}."""
    inline = body.inline_judge_config
    snapshot = None
    if body.judge_config_id is not None or inline is not None:
        snapshot = await catalog.resolve_judge_snapshot(
            org_id,
            body.judge_config_id,
            inline.model_ref_id if inline else None,
            inline.prompt_template if inline else None,
            inline.rubric if inline else None,
            inline is not None,
        )
    check = await checks.start_check(
        suite_id,
        org_id,
        body.target,
        GateThresholds(body.max_drop, body.min_score, body.max_regressed_items),
        baseline_run_id=body.baseline_run_id,
        judge_snapshot=snapshot,
        judge_config_id=body.judge_config_id,
    )
    return CheckCreated(
        check_id=check.id,
        target_run_id=check.target_run_id,
        baseline_run_id=check.baseline_run_id,
    )


@router.get("/checks/{check_id}", response_model=CheckResponse)
async def get_check(_: EvaluationReader, check_id: UUID, org_id: OrgId, checks: CheckServiceDep):
    return _check_response(await checks.report(await checks.get_check(check_id, org_id)))


# --- Weak spot clustering ---


@router.get("/weak-spots", response_model=WeakSpotResponse)
async def get_weak_spots(
    org_id: OrgId,
    _: EvaluationReader,
    service: WeakSpotServiceDep,
    days: int = Query(default=30, ge=1, le=90, description="Look back window in days"),
    threshold: float = Query(default=3.0, ge=0.0, le=5.0, description="Max avg score to consider weak (inclusive)"),
    n_clusters: int = Query(default=None, ge=2, le=20, description="Number of clusters; auto if omitted"),
    agent_id: UUID = Query(default=None, description="Limit to a specific agent"),
):
    """Clusters of low-scoring conversations; transcript previews are org-wide, so reading
    evaluation results is required."""
    result = await service.cluster(
        org_id=org_id,
        agent_id=agent_id,
        days=days,
        threshold=threshold,
        n_clusters=n_clusters,
    )
    return WeakSpotResponse(
        clusters=[
            WeakSpotCluster(
                cluster_id=c.cluster_id,
                size=c.size,
                avg_score=c.avg_score,
                theme=c.theme,
                items=[
                    WeakSpotItem(
                        score_id=UUID(i.score_id),
                        saved_conversation_id=UUID(i.saved_conversation_id),
                        label=i.label,
                        avg_score=i.avg_score,
                        preview_text=i.preview_text,
                    )
                    for i in c.items
                ],
            )
            for c in result.clusters
        ],
        total_weak_scores=result.total_weak_scores,
        threshold=result.threshold,
        note=result.note,
    )
