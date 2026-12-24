"""Evaluation run and score API endpoints (Phase 1.7)."""

from __future__ import annotations

import logging
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import get_current_principal
from apex.core.audit_actions import Action
from apex.services.audit_logger import AuditLogger, get_audit_logger
from apex.api.v1.schemas.evaluation import (
    CreateRunRequest,
    CreateRunResponse,
    HumanScoreRequest,
    InlineJudgeConfig,
    JudgeConfigCreate,
    JudgeConfigResponse,
    JudgeConfigUpdate,
    ListJudgeConfigsResponse,
    ListRunsResponse,
    ListSavedConversationsResponse,
    ListScoresResponse,
    ListTestSuitesResponse,
    RunDetailResponse,
    RunListItem,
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
from apex.core.config import settings
from apex.core.database import get_db
from apex.ml.evaluation.judge import DEFAULT_JUDGE_PROMPT_TEMPLATE
from apex.queue import enqueue_evaluation_run
from apex.repositories.evaluation_repository import (
    EvaluationJudgeConfigRepository,
    EvaluationRunRepository,
    EvaluationScoreRepository,
    SavedConversationRepository,
    TestSuiteRepository,
)
from apex.ml.rag.embeddings import EmbeddingService
from apex.repositories.model_ref_repository import ModelRefRepository
from apex.services.evaluation_service import EvaluationService
from apex.services.weak_spot_service import WeakSpotService
from apex.storage.conversation_state_store import ConversationStateStore

_weak_spot_embedding_service: EmbeddingService | None = None


def _get_embedding_service(request: Request) -> EmbeddingService:
    if hasattr(request.app.state, "embedding_service") and request.app.state.embedding_service:
        return request.app.state.embedding_service
    global _weak_spot_embedding_service
    if _weak_spot_embedding_service is None:
        _weak_spot_embedding_service = EmbeddingService()
    return _weak_spot_embedding_service


def get_weak_spot_service(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> WeakSpotService:
    return WeakSpotService(
        score_repo=EvaluationScoreRepository(db),
        embedding_service=_get_embedding_service(request),
    )

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/evaluation", tags=["evaluation"])


# --- Judge configs (Plan A.1) ---


@router.get("/judge-configs", response_model=ListJudgeConfigsResponse)
async def list_judge_configs(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    """List judge configs for the current organization (paginated)."""
    organization_id = UUID(user_data["org_id"])
    judge_repo = EvaluationJudgeConfigRepository(db)
    configs = await judge_repo.get_by_organization(
        organization_id=organization_id, skip=skip, limit=limit
    )
    total = await judge_repo.count_by_organization(organization_id)
    return ListJudgeConfigsResponse(
        items=[
            JudgeConfigResponse(
                id=c.id,
                name=c.name,
                prompt_template=c.prompt_template,
                rubric=c.rubric,
                model_ref_id=c.model_ref_id,
                organization_id=c.organization_id,
                created_at=c.created_at.isoformat(),
                updated_at=c.updated_at.isoformat(),
            )
            for c in configs
        ],
        total=total,
        skip=skip,
        limit=limit,
    )


@router.get("/judge-configs/{config_id}", response_model=JudgeConfigResponse)
async def get_judge_config(
    config_id: UUID,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    """Get a judge config by ID (must belong to your organization)."""
    organization_id = UUID(user_data["org_id"])
    judge_repo = EvaluationJudgeConfigRepository(db)
    config = await judge_repo.get_by_id_and_organization(config_id, organization_id)
    if not config:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Judge config not found",
        )
    return JudgeConfigResponse(
        id=config.id,
        name=config.name,
        prompt_template=config.prompt_template,
        rubric=config.rubric,
        model_ref_id=config.model_ref_id,
        organization_id=config.organization_id,
        created_at=config.created_at.isoformat(),
        updated_at=config.updated_at.isoformat(),
    )


@router.post(
    "/judge-configs",
    response_model=JudgeConfigResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_judge_config(
    body: JudgeConfigCreate,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    """Create a judge config (model_ref_id must belong to your organization)."""
    organization_id = UUID(user_data["org_id"])
    model_ref_repo = ModelRefRepository(db)
    model_ref = await model_ref_repo.get_for_org(body.model_ref_id, organization_id)
    if not model_ref:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Model ref not found or does not belong to your organization",
        )
    judge_repo = EvaluationJudgeConfigRepository(db)
    config = await judge_repo.create(
        name=body.name,
        prompt_template=body.prompt_template,
        rubric=body.rubric,
        model_ref_id=body.model_ref_id,
        organization_id=organization_id,
    )
    return JudgeConfigResponse(
        id=config.id,
        name=config.name,
        prompt_template=config.prompt_template,
        rubric=config.rubric,
        model_ref_id=config.model_ref_id,
        organization_id=config.organization_id,
        created_at=config.created_at.isoformat(),
        updated_at=config.updated_at.isoformat(),
    )


@router.patch("/judge-configs/{config_id}", response_model=JudgeConfigResponse)
async def update_judge_config(
    config_id: UUID,
    body: JudgeConfigUpdate,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    """Update a judge config (partial; only provided fields are updated)."""
    organization_id = UUID(user_data["org_id"])
    judge_repo = EvaluationJudgeConfigRepository(db)
    config = await judge_repo.get_by_id_and_organization(config_id, organization_id)
    if not config:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Judge config not found",
        )
    if body.model_ref_id is not None:
        model_ref_repo = ModelRefRepository(db)
        model_ref = await model_ref_repo.get_for_org(body.model_ref_id, organization_id)
        if not model_ref:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Model ref not found or does not belong to your organization",
            )
    update_data = body.model_dump(exclude_unset=True)
    config = await judge_repo.update(config_id, **update_data)
    if config is None:
        raise HTTPException(status_code=404, detail="Judge config not found")
    return JudgeConfigResponse(
        id=config.id,
        name=config.name,
        prompt_template=config.prompt_template,
        rubric=config.rubric,
        model_ref_id=config.model_ref_id,
        organization_id=config.organization_id,
        created_at=config.created_at.isoformat(),
        updated_at=config.updated_at.isoformat(),
    )


@router.delete("/judge-configs/{config_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_judge_config(
    config_id: UUID,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    """Delete a judge config (must belong to your organization)."""
    organization_id = UUID(user_data["org_id"])
    judge_repo = EvaluationJudgeConfigRepository(db)
    config = await judge_repo.get_by_id_and_organization(config_id, organization_id)
    if not config:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Judge config not found",
        )
    await judge_repo.delete(config_id)


# --- Saved conversations (Plan B.1) ---


@router.get(
    "/saved-conversations",
    response_model=ListSavedConversationsResponse,
)
async def list_saved_conversations(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    """List saved conversations for the current organization (paginated)."""
    organization_id = UUID(user_data["org_id"])
    repo = SavedConversationRepository(db)
    items = await repo.list_by_organization(
        organization_id=organization_id, skip=skip, limit=limit
    )
    total = await repo.count_by_organization(organization_id)
    return ListSavedConversationsResponse(
        items=[
            SavedConversationResponse(
                id=s.id,
                organization_id=s.organization_id,
                conversation_id=s.conversation_id,
                user_id=s.user_id,
                label=s.label,
                agent_id=s.agent_id,
                message_count=len(s.messages) if s.messages else 0,
                created_at=s.created_at.isoformat(),
                updated_at=s.updated_at.isoformat(),
            )
            for s in items
        ],
        total=total,
        skip=skip,
        limit=limit,
    )


@router.get(
    "/saved-conversations/{saved_id}",
    response_model=SavedConversationResponse,
)
async def get_saved_conversation(
    saved_id: UUID,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    """Get a saved conversation by ID (must belong to your organization)."""
    organization_id = UUID(user_data["org_id"])
    repo = SavedConversationRepository(db)
    saved = await repo.get_by_id_and_organization(saved_id, organization_id)
    if not saved:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Saved conversation not found",
        )
    return SavedConversationResponse(
        id=saved.id,
        organization_id=saved.organization_id,
        conversation_id=saved.conversation_id,
        user_id=saved.user_id,
        label=saved.label,
        agent_id=saved.agent_id,
        messages=saved.messages,
        message_count=len(saved.messages) if saved.messages else 0,
        created_at=saved.created_at.isoformat(),
        updated_at=saved.updated_at.isoformat(),
    )


@router.post(
    "/saved-conversations",
    response_model=SavedConversationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def persist_conversation(
    body: SaveConversationRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    """
    Save a conversation for evaluation. The conversation must exist in Redis for the
    current user (e.g. from Test Agent). user_id and organization_id are taken from auth.
    """
    organization_id = UUID(user_data["org_id"])
    user_id = UUID(user_data["sub"])
    redis = getattr(request.app.state, "redis", None)
    if not redis:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Redis unavailable; cannot verify conversation",
        )
    store = ConversationStateStore(
        redis,
        ttl_seconds=settings.conversation_state_ttl_seconds,
    )
    state = await store.get(str(user_id), body.conversation_id)
    if not state:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Conversation not found or no longer available; save from Test Agent while the conversation is active",
        )
    repo = SavedConversationRepository(db)
    saved = await repo.create(
        organization_id=organization_id,
        conversation_id=body.conversation_id,
        user_id=user_id,
        label=body.label,
        agent_id=body.agent_id,
        messages=state.messages,
    )
    return SavedConversationResponse(
        id=saved.id,
        organization_id=saved.organization_id,
        conversation_id=saved.conversation_id,
        user_id=saved.user_id,
        label=saved.label,
        agent_id=saved.agent_id,
        created_at=saved.created_at.isoformat(),
        updated_at=saved.updated_at.isoformat(),
    )


@router.delete(
    "/saved-conversations/{saved_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_saved_conversation(
    saved_id: UUID,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    """Delete a saved conversation (must belong to your organization)."""
    organization_id = UUID(user_data["org_id"])
    repo = SavedConversationRepository(db)
    saved = await repo.get_by_id_and_organization(saved_id, organization_id)
    if not saved:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Saved conversation not found",
        )
    await repo.delete(saved_id)


def _build_judge_snapshot_from_model_ref(model_ref) -> dict:
    """Build judge_config_snapshot dict from a ModelRef (with connection loaded)."""
    conn = model_ref.connection
    prov = (conn.provider or "openai").lower()
    snap: dict = {
        "model": model_ref.runtime_id,
        "provider": prov,
        "prompt_template": None,  # caller must set
        "rubric": None,
        "api_key_env_var": conn.api_key_env_var,
        "base_url": conn.base_url,
    }
    if prov == "azure_openai":
        cfg = conn.config or {}
        if cfg.get("api_version"):
            snap["api_version"] = cfg["api_version"]
    return snap


async def _resolve_judge_config_snapshot(
    db: AsyncSession,
    organization_id: UUID,
    judge_config_id: UUID | None,
    inline_judge_config: InlineJudgeConfig | None,
) -> dict:
    """
    Resolve request to a judge_config_snapshot dict for storage on the run.
    Requires exactly one of judge_config_id or inline_judge_config (with model_ref_id).
    No defaults; fails if neither provided or inline is missing model_ref_id.
    """
    if judge_config_id is not None and inline_judge_config is not None:
        raise ValueError("Provide either judge_config_id or inline_judge_config, not both")

    if judge_config_id is None and inline_judge_config is None:
        raise ValueError(
            "Must provide judge_config_id or inline_judge_config; evaluation requires explicit judge configuration"
        )

    if judge_config_id is not None:
        judge_repo = EvaluationJudgeConfigRepository(db)
        model_ref_repo = ModelRefRepository(db)
        config = await judge_repo.get_by_id_and_organization(judge_config_id, organization_id)
        if not config:
            raise ValueError(f"Judge config {judge_config_id} not found")
        model_ref = await model_ref_repo.get_for_org(config.model_ref_id, organization_id)
        if not model_ref or not model_ref.connection:
            raise ValueError("Judge config model ref or connection not found")
        snapshot = _build_judge_snapshot_from_model_ref(model_ref)
        snapshot["prompt_template"] = config.prompt_template
        snapshot["rubric"] = config.rubric
        return snapshot

    # Inline (required model_ref_id)
    assert inline_judge_config is not None  # guaranteed by the checks above
    if inline_judge_config.model_ref_id is None:
        raise ValueError(
            "inline_judge_config must include model_ref_id; evaluation requires explicit judge model"
        )
    model_ref_repo = ModelRefRepository(db)
    model_ref = await model_ref_repo.get_for_org(
        inline_judge_config.model_ref_id, organization_id
    )
    if not model_ref or not model_ref.connection:
        raise ValueError("Inline model_ref_id not found")
    snapshot = _build_judge_snapshot_from_model_ref(model_ref)
    snapshot["prompt_template"] = (
        inline_judge_config.prompt_template or DEFAULT_JUDGE_PROMPT_TEMPLATE
    )
    snapshot["rubric"] = inline_judge_config.rubric
    return snapshot


@router.post("/runs", response_model=CreateRunResponse, status_code=status.HTTP_201_CREATED)
async def create_evaluation_run(
    body: CreateRunRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
    audit: AuditLogger = Depends(get_audit_logger),
):
    """
    Create an evaluation run, enqueue it for the worker, and return run_id.
    Body: scope_type, scope_payload, and either judge_config_id or inline_judge_config (with model_ref_id required).
    """
    organization_id = UUID(user_data["org_id"])
    if body.scope_type not in ("single", "batch", "conversation"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="scope_type must be 'single', 'batch', or 'conversation'",
        )
    saved_conv_id = body.scope_payload.get("saved_conversation_id")
    if saved_conv_id is not None:
        try:
            sid = UUID(saved_conv_id) if isinstance(saved_conv_id, str) else saved_conv_id
        except (TypeError, ValueError):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid saved_conversation_id",
            )
        saved_repo = SavedConversationRepository(db)
        saved = await saved_repo.get_by_id_and_organization(sid, organization_id)
        if not saved:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Saved conversation not found or not in this organization",
            )
        if not saved.messages:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Saved conversation has no message snapshot; save it again from Test Agent",
            )
    try:
        judge_snapshot = await _resolve_judge_config_snapshot(
            db, organization_id, body.judge_config_id, body.inline_judge_config
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    run_repo = EvaluationRunRepository(db)
    score_repo = EvaluationScoreRepository(db)
    redis = getattr(request.app.state, "redis", None)
    if not redis:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Redis unavailable; cannot enqueue evaluation jobs",
        )
    store = ConversationStateStore(
        redis,
        ttl_seconds=settings.conversation_state_ttl_seconds,
    )
    svc = EvaluationService(
        run_repo=run_repo,
        score_repo=score_repo,
        conversation_state_store=store,
    )
    run = await svc.create_run(
        name=body.name,
        scope_type=body.scope_type,
        scope_payload=body.scope_payload,
        judge_config_snapshot=judge_snapshot,
        organization_id=organization_id,
        agent_id=body.agent_id,
        judge_config_id=body.judge_config_id,
    )
    await enqueue_evaluation_run(redis, run.id)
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
async def get_evaluation_run(
    run_id: UUID,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    """Get run status and summary (e.g. score count)."""
    organization_id = UUID(user_data["org_id"])
    run_repo = EvaluationRunRepository(db)
    score_repo = EvaluationScoreRepository(db)
    run = await run_repo.get(run_id)
    if not run or run.organization_id != organization_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Evaluation run not found",
        )
    score_count = await score_repo.count_by_run_id(run_id)
    return RunDetailResponse(
        id=run.id,
        name=run.name,
        scope_type=run.scope_type,
        status=run.status,
        score_count=score_count,
        error_message=run.error_message,
        organization_id=run.organization_id,
        agent_id=run.agent_id,
        judge_config_id=run.judge_config_id,
        created_at=run.created_at.isoformat(),
        updated_at=run.updated_at.isoformat(),
    )


@router.get("/runs/{run_id}/scores", response_model=ListScoresResponse)
async def list_evaluation_scores(
    run_id: UUID,
    skip: int = 0,
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    """List scores for a run (paginated)."""
    organization_id = UUID(user_data["org_id"])
    run_repo = EvaluationRunRepository(db)
    score_repo = EvaluationScoreRepository(db)
    run = await run_repo.get(run_id)
    if not run or run.organization_id != organization_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Evaluation run not found",
        )
    total = await score_repo.count_by_run_id(run_id)
    scores = await score_repo.list_by_run_id(run_id, skip=skip, limit=limit)
    return ListScoresResponse(
        run_id=run_id,
        items=[
            ScoreResponse(
                id=s.id,
                run_id=s.run_id,
                conversation_id=s.conversation_id,
                turn_index=s.turn_index,
                scores=s.scores,
                raw_judge_output=s.raw_judge_output,
                human_score=s.human_score,
                human_comment=s.human_comment,
                human_reviewed_at=s.human_reviewed_at.isoformat() if s.human_reviewed_at else None,
                saved_conversation_id=s.saved_conversation_id,
                created_at=s.created_at.isoformat(),
            )
            for s in scores
        ],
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
    run_id: UUID,
    score_id: UUID,
    body: HumanScoreRequest,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    """
    Record a human score and optional comment for a given evaluation score.
    The score must belong to the specified run; the run must belong to your organization.
    """
    organization_id = UUID(user_data["org_id"])
    run_repo = EvaluationRunRepository(db)
    score_repo = EvaluationScoreRepository(db)
    run = await run_repo.get(run_id)
    if not run or run.organization_id != organization_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Evaluation run not found",
        )
    score = await score_repo.set_human_review(
        score_id=score_id,
        run_id=run_id,
        human_score=body.score,
        human_comment=body.comment,
    )
    if not score:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Evaluation score not found for this run",
        )
    return ScoreResponse(
        id=score.id,
        run_id=score.run_id,
        conversation_id=score.conversation_id,
        turn_index=score.turn_index,
        scores=score.scores,
        raw_judge_output=score.raw_judge_output,
        human_score=score.human_score,
        human_comment=score.human_comment,
        human_reviewed_at=score.human_reviewed_at.isoformat() if score.human_reviewed_at else None,
        saved_conversation_id=score.saved_conversation_id,
        created_at=score.created_at.isoformat(),
    )


@router.get("/runs", response_model=ListRunsResponse)
async def list_evaluation_runs(
    run_status: str | None = Query(None, alias="status", description="Filter by run status"),
    created_after: datetime | None = None,
    created_before: datetime | None = None,
    skip: int = 0,
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    """List evaluation runs (filter by time, status)."""
    organization_id = UUID(user_data["org_id"])
    run_repo = EvaluationRunRepository(db)
    score_repo = EvaluationScoreRepository(db)
    runs = await run_repo.list_by_organization(
        organization_id=organization_id,
        status=run_status,
        created_after=created_after,
        created_before=created_before,
        skip=skip,
        limit=limit,
    )
    total = await run_repo.count_by_organization(
        organization_id=organization_id,
        status=run_status,
        created_after=created_after,
        created_before=created_before,
    )
    items = []
    for run in runs:
        count = await score_repo.count_by_run_id(run.id)
        items.append(
            RunListItem(
                id=run.id,
                name=run.name,
                scope_type=run.scope_type,
                status=run.status,
                score_count=count,
                error_message=run.error_message,
                created_at=run.created_at.isoformat(),
                updated_at=run.updated_at.isoformat(),
            )
        )
    return ListRunsResponse(items=items, total=total, skip=skip, limit=limit)


@router.get("/trends", response_model=TrendsResponse)
async def get_score_trends(
    days: int = Query(30, ge=1, le=365, description="Lookback window in days"),
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    """Daily average scores per agent for completed runs in the last N days."""
    from collections import defaultdict

    organization_id = UUID(user_data["org_id"])
    score_repo = EvaluationScoreRepository(db)
    raw = await score_repo.get_score_trends(organization_id, days=days)

    groups: dict[tuple, dict] = defaultdict(lambda: {"score_means": [], "agent_name": None})
    for row in raw:
        key = (row["date"], row["agent_id"])
        scores = row["scores"]
        if scores:
            mean = sum(float(v) for v in scores.values()) / len(scores)
            groups[key]["score_means"].append(mean)
        if groups[key]["agent_name"] is None:
            groups[key]["agent_name"] = row["agent_name"]

    data_points = []
    for (date, agent_id), val in sorted(groups.items()):
        means = val["score_means"]
        if not means:
            continue
        data_points.append(
            ScoreTrendPoint(
                date=date,
                agent_id=agent_id,
                agent_name=val["agent_name"],
                avg_score=round(sum(means) / len(means), 2),
                score_count=len(means),
            )
        )

    return TrendsResponse(data_points=data_points)


# --- Test suites ---


def _suite_response(suite) -> TestSuiteResponse:
    return TestSuiteResponse(
        id=suite.id,
        name=suite.name,
        organization_id=suite.organization_id,
        agent_id=suite.agent_id,
        saved_conversation_ids=[UUID(s) if isinstance(s, str) else s for s in (suite.saved_conversation_ids or [])],
        created_at=suite.created_at.isoformat(),
        updated_at=suite.updated_at.isoformat(),
    )


@router.get("/test-suites", response_model=ListTestSuitesResponse)
async def list_test_suites(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    organization_id = UUID(user_data["org_id"])
    repo = TestSuiteRepository(db)
    items = await repo.list_by_organization(organization_id, skip=skip, limit=limit)
    total = await repo.count_by_organization(organization_id)
    return ListTestSuitesResponse(
        items=[_suite_response(s) for s in items],
        total=total, skip=skip, limit=limit,
    )


@router.post("/test-suites", response_model=TestSuiteResponse, status_code=status.HTTP_201_CREATED)
async def create_test_suite(
    body: TestSuiteCreate,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    organization_id = UUID(user_data["org_id"])
    repo = TestSuiteRepository(db)
    suite = await repo.create(
        name=body.name,
        organization_id=organization_id,
        agent_id=body.agent_id,
        saved_conversation_ids=[str(s) for s in body.saved_conversation_ids],
    )
    await db.commit()
    return _suite_response(suite)


@router.get("/test-suites/{suite_id}", response_model=TestSuiteResponse)
async def get_test_suite(
    suite_id: UUID,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    organization_id = UUID(user_data["org_id"])
    repo = TestSuiteRepository(db)
    suite = await repo.get_by_id_and_organization(suite_id, organization_id)
    if not suite:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test suite not found")
    return _suite_response(suite)


@router.patch("/test-suites/{suite_id}", response_model=TestSuiteResponse)
async def update_test_suite(
    suite_id: UUID,
    body: TestSuiteUpdate,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    organization_id = UUID(user_data["org_id"])
    repo = TestSuiteRepository(db)
    suite = await repo.get_by_id_and_organization(suite_id, organization_id)
    if not suite:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test suite not found")
    update_data = body.model_dump(exclude_unset=True)
    if "saved_conversation_ids" in update_data and update_data["saved_conversation_ids"] is not None:
        update_data["saved_conversation_ids"] = [str(s) for s in update_data["saved_conversation_ids"]]
    suite = await repo.update(suite_id, **update_data)
    await db.commit()
    return _suite_response(suite)


@router.delete("/test-suites/{suite_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_test_suite(
    suite_id: UUID,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    organization_id = UUID(user_data["org_id"])
    repo = TestSuiteRepository(db)
    suite = await repo.get_by_id_and_organization(suite_id, organization_id)
    if not suite:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test suite not found")
    await repo.delete(suite_id)
    await db.commit()


@router.post("/test-suites/{suite_id}/run", response_model=CreateRunResponse, status_code=status.HTTP_201_CREATED)
async def run_test_suite(
    suite_id: UUID,
    body: RunSuiteRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    """Trigger a batch evaluation run for a test suite."""
    organization_id = UUID(user_data["org_id"])
    suite_repo = TestSuiteRepository(db)
    suite = await suite_repo.get_by_id_and_organization(suite_id, organization_id)
    if not suite:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test suite not found")
    if not suite.saved_conversation_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Test suite has no conversations")

    try:
        judge_snapshot = await _resolve_judge_config_snapshot(
            db, organization_id, body.judge_config_id, body.inline_judge_config
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    redis = getattr(request.app.state, "redis", None)
    if not redis:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Redis unavailable")

    run_repo = EvaluationRunRepository(db)
    score_repo = EvaluationScoreRepository(db)
    store = ConversationStateStore(redis, ttl_seconds=settings.conversation_state_ttl_seconds)
    svc = EvaluationService(run_repo=run_repo, score_repo=score_repo, conversation_state_store=store)

    scope_payload = {"items": [{"saved_conversation_id": str(s)} for s in suite.saved_conversation_ids]}
    run = await svc.create_run(
        name=body.name or f"{suite.name} — run",
        scope_type="batch",
        scope_payload=scope_payload,
        judge_config_snapshot=judge_snapshot,
        organization_id=organization_id,
        agent_id=suite.agent_id,
        judge_config_id=body.judge_config_id,
    )
    # Link run to suite
    await run_repo.update(run.id, test_suite_id=suite_id)
    await db.commit()
    await enqueue_evaluation_run(redis, run.id)
    return CreateRunResponse(run_id=run.id)


@router.get("/test-suites/{suite_id}/runs", response_model=list[SuiteRunListItem])
async def list_suite_runs(
    suite_id: UUID,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    organization_id = UUID(user_data["org_id"])
    suite_repo = TestSuiteRepository(db)
    suite = await suite_repo.get_by_id_and_organization(suite_id, organization_id)
    if not suite:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test suite not found")
    run_repo = EvaluationRunRepository(db)
    score_repo = EvaluationScoreRepository(db)
    runs = await run_repo.list_by_test_suite(suite_id, organization_id)
    items = []
    for run in runs:
        count = await score_repo.count_by_run_id(run.id)
        items.append(SuiteRunListItem(
            id=run.id,
            name=run.name,
            status=run.status,
            score_count=count,
            error_message=run.error_message,
            created_at=run.created_at.isoformat(),
        ))
    return items


@router.get("/test-suites/{suite_id}/compare", response_model=SuiteCompareResponse)
async def compare_suite_runs(
    suite_id: UUID,
    new_run_id: UUID = Query(...),
    baseline_run_id: UUID = Query(...),
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    """Compare scores between two runs of the same test suite."""
    organization_id = UUID(user_data["org_id"])
    suite_repo = TestSuiteRepository(db)
    suite = await suite_repo.get_by_id_and_organization(suite_id, organization_id)
    if not suite:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test suite not found")

    saved_ids = [UUID(s) if isinstance(s, str) else s for s in (suite.saved_conversation_ids or [])]
    score_repo = EvaluationScoreRepository(db)
    saved_repo = SavedConversationRepository(db)

    all_scores = await score_repo.list_by_run_ids_and_saved_conv(
        [new_run_id, baseline_run_id], saved_ids
    )

    # Index scores by (run_id, saved_conversation_id) → avg of score dimensions
    def _avg(scores_dict: dict) -> float:
        vals = [float(v) for v in scores_dict.values() if isinstance(v, (int, float))]
        return sum(vals) / len(vals) if vals else 0.0

    by_run_conv: dict[tuple, float] = {}
    for s in all_scores:
        if s.saved_conversation_id:
            by_run_conv[(str(s.run_id), str(s.saved_conversation_id))] = _avg(s.scores)

    items = []
    for saved_id in saved_ids:
        saved = await saved_repo.get_by_id_and_organization(saved_id, organization_id)
        label = saved.label if saved else str(saved_id)[:8]
        baseline = by_run_conv.get((str(baseline_run_id), str(saved_id)))
        new = by_run_conv.get((str(new_run_id), str(saved_id)))
        delta = round(new - baseline, 2) if new is not None and baseline is not None else None
        items.append(SuiteCompareItem(
            saved_conversation_id=str(saved_id),
            label=label,
            baseline_avg_score=round(baseline, 2) if baseline is not None else None,
            new_avg_score=round(new, 2) if new is not None else None,
            delta=delta,
        ))

    scored_items = [i for i in items if i.baseline_avg_score is not None and i.new_avg_score is not None]
    baseline_overall = round(sum(i.baseline_avg_score or 0.0 for i in scored_items) / len(scored_items), 2) if scored_items else None
    new_overall = round(sum(i.new_avg_score or 0.0 for i in scored_items) / len(scored_items), 2) if scored_items else None
    overall_delta = round(new_overall - baseline_overall, 2) if new_overall is not None and baseline_overall is not None else None

    return SuiteCompareResponse(
        suite_id=str(suite_id),
        baseline_run_id=str(baseline_run_id),
        new_run_id=str(new_run_id),
        items=items,
        baseline_overall=baseline_overall,
        new_overall=new_overall,
        overall_delta=overall_delta,
    )


# --- Weak spot clustering ---


@router.get("/weak-spots", response_model=WeakSpotResponse)
async def get_weak_spots(
    days: int = Query(default=30, ge=1, le=90, description="Look back window in days"),
    threshold: float = Query(default=3.0, ge=0.0, le=5.0, description="Max avg score to consider weak (inclusive)"),
    n_clusters: int = Query(default=None, ge=2, le=20, description="Number of clusters; auto if omitted"),
    agent_id: UUID = Query(default=None, description="Limit to a specific agent"),
    user_data: dict = Depends(get_current_principal),
    service: WeakSpotService = Depends(get_weak_spot_service),
):
    org_id = UUID(user_data["organization_id"])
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
