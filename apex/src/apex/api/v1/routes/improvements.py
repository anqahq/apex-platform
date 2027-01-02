"""Fix suggester: POST /evaluation/improvements."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.v1.agent_providers import AgentEditor, AgentServiceDep, OrgId
from apex.api.v1.evaluation_providers import (
    CatalogDep,
    CheckServiceDep,
    RunOnChangeDep,
)
from apex.api.v1.schemas.evaluation import ImprovementRequest, ImprovementResponse
from apex.core.audit_actions import Action
from apex.core.database import get_db
from apex.repositories.connection_repository import ConnectionRepository
from apex.repositories.evaluation_repository import EvaluationScoreRepository
from apex.runtime import AgentRuntime
from apex.runtime.factory import get_agent_runtime
from apex.services.audit_logger import AuditLogger, get_audit_logger
from apex.services.improvement_service import ImprovementService

router = APIRouter(prefix="/evaluation", tags=["evaluation"])


def get_improvement_service(
    catalog: CatalogDep,
    agents: AgentServiceDep,
    checks: CheckServiceDep,
    run_on_change: RunOnChangeDep,
    db: AsyncSession = Depends(get_db),
    runtime: AgentRuntime = Depends(get_agent_runtime),
) -> ImprovementService:
    return ImprovementService(
        score_repo=EvaluationScoreRepository(db),
        catalog=catalog,
        agents=agents,
        checks=checks,
        run_on_change=run_on_change,
        connection_repo=ConnectionRepository(db),
        runtime=runtime,
    )


ImprovementServiceDep = Annotated[ImprovementService, Depends(get_improvement_service)]
Audit = Annotated[AuditLogger, Depends(get_audit_logger)]


@router.post(
    "/improvements", response_model=ImprovementResponse, status_code=status.HTTP_201_CREATED
)
async def suggest_improvement(
    request: Request,
    body: ImprovementRequest,
    org_id: OrgId,
    principal: AgentEditor,
    service: ImprovementServiceDep,
    audit: Audit,
):
    """Ask the org's judge model for a fix for a weak-spot cluster. Writes only the agent's draft
    (never live config), a "Weak spot: <theme>" suite and a check of the draft on it; missing
    knowledge comes back as topics. A model failure or unusable output is a 502 and writes nothing."""
    result = await service.suggest(
        org_id, body.agent_id, body.score_ids, body.judge_config_id, body.theme
    )
    await audit.log(
        action=Action.AGENT_UPDATED,
        resource_type="agent",
        resource_id=body.agent_id,
        payload={
            "draft": "saved" if result.draft_written else "unchanged",
            "suite_id": str(result.suite_id),
            "source": "improvement",
        },
        principal=principal,
        request=request,
    )
    s = result.suggestion
    return ImprovementResponse(
        diagnosis=s.diagnosis,
        kind=s.kind,
        instructions=s.instructions,
        missing_topics=s.missing_topics,
        rationale=s.rationale,
        draft_saved=result.draft_written,
        suite_id=result.suite_id,
        check_id=result.check_id,
        based_on_draft=result.based_on_draft,
    )
