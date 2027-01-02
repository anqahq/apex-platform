"""Manifest endpoints: apply an `apex.yaml` and export an agent back to one (thin)."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from apex.api.v1.agent_events import fire_agent_updated
from apex.api.v1.agent_providers import (
    AgentEditor,
    ManifestServiceDep,
    OrgId,
    UserId,
    WebhookServiceDep,
)
from apex.core.audit_actions import Action
from apex.manifest import Manifest
from apex.services.audit_logger import AuditLogger, get_audit_logger

router = APIRouter(tags=["manifest"])

Audit = Annotated[AuditLogger, Depends(get_audit_logger)]


class ManifestApplyRequest(BaseModel):
    manifest: Manifest
    mode: Literal["draft", "ship", "create"] = "draft"


class ManifestApplyResponse(BaseModel):
    agent_id: UUID
    mode: Literal["draft", "ship", "create"]
    created: bool
    draft: bool
    shipped: bool
    judge_config_id: UUID | None = None
    suite_ids: list[UUID]


@router.post("/manifest/apply", response_model=ManifestApplyResponse)
async def apply_manifest(
    request: Request,
    body: ManifestApplyRequest,
    org_id: OrgId,
    user_id: UserId,
    user_data: AgentEditor,
    service: ManifestServiceDep,
    webhook_svc: WebhookServiceDep,
    audit: Audit,
):
    """Upsert the agent (draft, ship or create), its judge config and its test suites by name."""
    result = await service.apply(org_id, user_id, body.manifest, body.mode)
    if result.shipped or result.created:
        await fire_agent_updated(
            webhook_svc, org_id, result.agent_id, body.manifest.agent.name, [f"manifest:{body.mode}"]
        )
    await audit.log(
        action=Action.AGENT_UPDATED,
        resource_type="agent",
        resource_id=result.agent_id,
        payload={"manifest": body.mode},
        principal=user_data,
        request=request,
    )
    return ManifestApplyResponse(
        agent_id=result.agent_id,
        mode=result.mode,
        created=result.created,
        draft=result.draft,
        shipped=result.shipped,
        judge_config_id=result.judge_id,
        suite_ids=result.suite_ids,
    )


@router.get("/agents/{agent_id}/manifest", response_model=Manifest, response_model_exclude_none=True)
async def export_manifest(
    agent_id: UUID,
    org_id: OrgId,
    service: ManifestServiceDep,
    draft: bool = False,
    judge: str | None = None,
):
    """The agent as a manifest: live config (``draft=true``: its draft), its suites, optional judge by name."""
    return await service.export(org_id, agent_id, draft=draft, judge_name=judge)
