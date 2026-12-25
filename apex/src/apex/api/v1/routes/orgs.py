"""Org-level quota endpoints (enterprise)."""

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import (
    get_current_principal,
    require_enterprise,
    require_feature,
    require_permission,
)
from apex.core.config import settings
from apex.core.database import get_db
from apex.repositories.org_quota_repository import OrgQuotaRepository
from apex.repositories.retention_repository import RetentionPolicyRepository
from apex.services.quota_service import QuotaService

router = APIRouter(prefix="/orgs", tags=["orgs"])


class QuotaResponse(BaseModel):
    period: str
    reset_at: str
    tokens_used: int
    requests_used: int
    monthly_token_limit: Optional[int]
    monthly_request_limit: Optional[int]
    alert_threshold_pct: int


class QuotaUpdate(BaseModel):
    monthly_token_limit: Optional[int] = Field(None, ge=0)
    monthly_request_limit: Optional[int] = Field(None, ge=0)
    alert_threshold_pct: int = Field(80, ge=1, le=100)


def _get_quota_service(request: Request, db: AsyncSession = Depends(get_db)) -> QuotaService:
    redis = getattr(request.app.state, "redis", None)
    if redis is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Redis unavailable — quota tracking requires Redis",
        )
    return QuotaService(repo=OrgQuotaRepository(db), redis=redis)


@router.get("/quota", response_model=QuotaResponse, dependencies=[Depends(require_enterprise)])
async def get_org_quota(
    user_data: dict = Depends(get_current_principal),
    svc: QuotaService = Depends(_get_quota_service),
):
    org_id = UUID(user_data["org_id"])
    return await svc.usage(org_id)


@router.put(
    "/{org_id}/quota", response_model=QuotaResponse, dependencies=[Depends(require_enterprise)]
)
async def set_org_quota(
    org_id: UUID,
    body: QuotaUpdate,
    user_data: dict = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
    svc: QuotaService = Depends(_get_quota_service),
):
    caller_org = UUID(user_data["org_id"])
    if caller_org != org_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

    await OrgQuotaRepository(db).upsert(
        org_id=org_id,
        monthly_token_limit=body.monthly_token_limit,
        monthly_request_limit=body.monthly_request_limit,
        alert_threshold_pct=body.alert_threshold_pct,
    )
    return await svc.usage(org_id)


class RetentionResponse(BaseModel):
    retain_conversations_days: Optional[int]
    retain_audit_logs_days: Optional[int]
    retain_eval_scores_days: Optional[int]
    enabled: bool


class RetentionUpdate(BaseModel):
    retain_conversations_days: Optional[int] = Field(None, ge=1)
    retain_audit_logs_days: Optional[int] = Field(None, ge=1)
    retain_eval_scores_days: Optional[int] = Field(None, ge=1)
    enabled: bool = False


@router.get(
    "/retention",
    response_model=RetentionResponse,
    dependencies=[Depends(require_feature("retention")), Depends(require_enterprise)],
)
async def get_org_retention(
    user_data: dict = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    org_id = UUID(user_data["org_id"])
    policy = await RetentionPolicyRepository(db).get_by_org(org_id)
    if policy is None:
        return RetentionResponse(
            retain_conversations_days=None,
            retain_audit_logs_days=None,
            retain_eval_scores_days=None,
            enabled=False,
        )
    return RetentionResponse(
        retain_conversations_days=policy.retain_conversations_days,
        retain_audit_logs_days=policy.retain_audit_logs_days,
        retain_eval_scores_days=policy.retain_eval_scores_days,
        enabled=policy.enabled,
    )


@router.put(
    "/{org_id}/retention",
    response_model=RetentionResponse,
    dependencies=[
        Depends(require_feature("retention")),
        Depends(require_enterprise),
        Depends(require_permission("org:manage")),
    ],
)
async def set_org_retention(
    org_id: UUID,
    body: RetentionUpdate,
    user_data: dict = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    caller_org = UUID(user_data["org_id"])
    if caller_org != org_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

    floor = settings.retention_audit_floor_days
    if body.retain_audit_logs_days is not None and body.retain_audit_logs_days < floor:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"retain_audit_logs_days must be at least {floor} (compliance floor)",
        )

    policy = await RetentionPolicyRepository(db).upsert(
        org_id,
        retain_conversations_days=body.retain_conversations_days,
        retain_audit_logs_days=body.retain_audit_logs_days,
        retain_eval_scores_days=body.retain_eval_scores_days,
        enabled=body.enabled,
    )
    await db.commit()
    await db.refresh(policy)
    return RetentionResponse(
        retain_conversations_days=policy.retain_conversations_days,
        retain_audit_logs_days=policy.retain_audit_logs_days,
        retain_eval_scores_days=policy.retain_eval_scores_days,
        enabled=policy.enabled,
    )
