"""Agent endpoints (thin: validate, delegate, map)."""

import logging
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status

from apex.api.dependencies import get_current_principal
from apex.api.v1.agent_events import fire_agent_updated
from apex.api.v1.agent_providers import (
    AgentEditor,
    AgentServiceDep,
    OrgId,
    PublicTokenServiceDep,
    UserId,
    WebhookServiceDep,
)
from apex.api.v1.evaluation_providers import RunOnChangeDep
from apex.api.v1.mappers import (
    agent_response,
    agent_version_response,
    public_token_response,
)
from apex.api.v1.schemas.agents import (
    AgentConfigSnapshot,
    AgentCreate,
    AgentResponse,
    AgentUpdate,
    AgentVersionResponse,
    DraftShipRequest,
    PublicTokenCreate,
    PublicTokenCreateResponse,
    PublicTokenResponse,
)
from apex.core.audit_actions import Action
from apex.core.exceptions import NotFoundError, ValidationError
from apex.services.audit_logger import AuditLogger, get_audit_logger

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agents", tags=["agents"])

Audit = Annotated[AuditLogger, Depends(get_audit_logger)]

_UPDATE_OPTIONAL_FIELDS = ("accepted_mime_types", "self_querying_enabled", "guardrail_config", "pii_config")


def _agent_not_found(agent_id: UUID) -> NotFoundError:
    return NotFoundError(f"Agent {agent_id} not found")


@router.post("", response_model=AgentResponse, status_code=status.HTTP_201_CREATED)
async def create_agent(
    request: Request,
    agent_data: AgentCreate,
    org_id: OrgId,
    user_data: AgentEditor,
    agent_service: AgentServiceDep,
    audit: Audit,
):
    """Create a new agent."""
    logger.info(
        f"Creating agent with data: name={agent_data.name}, model_ref_id={agent_data.model_ref_id}"
    )
    try:
        agent = await agent_service.create_agent(
            name=agent_data.name,
            organization_id=org_id,
            model_ref_id=agent_data.model_ref_id,
            description=agent_data.description,
            system_message=agent_data.system_message,
            max_iterations=agent_data.max_iterations,
            temperature=agent_data.temperature,
            max_tokens=agent_data.max_tokens,
            config=agent_data.config,
            tool_ids=agent_data.tool_ids,
            knowledge_base_ids=agent_data.knowledge_base_ids,
            self_querying_enabled=agent_data.self_querying_enabled,
            accepted_mime_types=agent_data.accepted_mime_types,
        )
    except ValueError as e:
        raise ValidationError(str(e))

    reloaded = await agent_service.get_agent(agent.id, org_id)
    if reloaded is not None:
        agent = reloaded
    await audit.log(
        action=Action.AGENT_CREATED,
        resource_type="agent",
        resource_id=agent.id,
        payload={"after": {"name": agent.name, "id": str(agent.id)}},
        principal=user_data,
        request=request,
    )
    return agent_response(agent)


@router.get("", response_model=list[AgentResponse])
async def list_agents(
    org_id: OrgId,
    agent_service: AgentServiceDep,
    skip: int = 0,
    limit: int = 100,
):
    """List all agents for the organization."""
    agents = await agent_service.list_agents_with_tools(org_id, skip=skip, limit=limit)
    return [agent_response(a) for a in agents]


@router.get("/default", response_model=AgentResponse)
async def get_default_agent(org_id: OrgId, agent_service: AgentServiceDep):
    """Get the default agent for the organization."""
    agent = await agent_service.get_default_agent(org_id)
    if not agent:
        raise NotFoundError("No agents found for this organization")
    return agent_response(agent)


@router.get("/guardrail-providers")
async def list_guardrail_providers(
    request: Request,
    user_data: dict = Depends(get_current_principal),
) -> dict:
    """Return which guardrail providers are available for each check type.

    The result reflects what is actually registered at runtime — enterprise
    providers (Lakera, Perspective) only appear when their env vars are set.
    """
    registry = getattr(request.app.state, "guardrail_registry", None)
    if registry is None:
        return {"checks": {}}
    check_types = ("injection", "toxicity", "confidence")
    return {
        "checks": {
            ct: [
                {"name": p.name, "needs_credentials": p.needs_credentials}
                for p in registry.get_for_check(ct)
                if p.name != "noop"
            ]
            for ct in check_types
        }
    }


@router.get("/{agent_id}", response_model=AgentResponse)
async def get_agent(agent_id: UUID, org_id: OrgId, agent_service: AgentServiceDep):
    """Get an agent by ID."""
    agent = await agent_service.get_agent(agent_id, org_id)
    if not agent:
        raise _agent_not_found(agent_id)
    return agent_response(agent)


@router.put("/{agent_id}", response_model=AgentResponse)
async def update_agent(
    request: Request,
    agent_id: UUID,
    agent_data: AgentUpdate,
    org_id: OrgId,
    user_id: UserId,
    user_data: AgentEditor,
    agent_service: AgentServiceDep,
    webhook_svc: WebhookServiceDep,
    audit: Audit,
):
    """Update an agent."""
    before_agent = await agent_service.get_agent(agent_id, org_id)
    before_snapshot = {"name": before_agent.name} if before_agent else {}

    update_kwargs: dict[str, Any] = dict(
        agent_id=agent_id,
        organization_id=org_id,
        name=agent_data.name,
        description=agent_data.description,
        model_ref_id=agent_data.model_ref_id,
        system_message=agent_data.system_message,
        max_iterations=agent_data.max_iterations,
        temperature=agent_data.temperature,
        max_tokens=agent_data.max_tokens,
        config=agent_data.config,
        tool_ids=agent_data.tool_ids,
        knowledge_base_ids=agent_data.knowledge_base_ids,
        user_id=user_id,
    )
    update_kwargs.update(
        {
            f: getattr(agent_data, f)
            for f in _UPDATE_OPTIONAL_FIELDS
            if f in agent_data.model_fields_set
        }
    )
    try:
        agent = await agent_service.update_agent(**update_kwargs)
    except ValueError as e:
        raise ValidationError(str(e))
    if not agent:
        raise _agent_not_found(agent_id)

    await webhook_svc.fire_event(
        org_id=org_id,
        event="agent.updated",
        data={
            "agent_id": str(agent_id),
            "name": agent.name,
            "changed_fields": sorted(agent_data.model_fields_set),
        },
    )
    await audit.log(
        action=Action.AGENT_UPDATED,
        resource_type="agent",
        resource_id=agent_id,
        payload={"before": before_snapshot, "after": {"name": agent.name}},
        principal=user_data,
        request=request,
    )
    return agent_response(agent)


@router.get(
    "/{agent_id}/versions",
    response_model=list[AgentVersionResponse],
)
async def list_agent_versions(agent_id: UUID, org_id: OrgId, agent_service: AgentServiceDep):
    versions = await agent_service.list_versions(agent_id, org_id)
    if versions is None:
        raise _agent_not_found(agent_id)
    return [agent_version_response(v) for v in versions]


@router.get(
    "/{agent_id}/versions/{version_number}",
    response_model=AgentVersionResponse,
)
async def get_agent_version(
    agent_id: UUID, version_number: int, org_id: OrgId, agent_service: AgentServiceDep
):
    version = await agent_service.get_version(agent_id, org_id, version_number)
    if version is None:
        raise NotFoundError("Version not found")
    return agent_version_response(version)


@router.post(
    "/{agent_id}/versions/{version_number}/restore",
    response_model=AgentResponse,
)
async def restore_agent_version(
    request: Request,
    agent_id: UUID,
    version_number: int,
    org_id: OrgId,
    user_id: UserId,
    user_data: AgentEditor,
    agent_service: AgentServiceDep,
    webhook_svc: WebhookServiceDep,
    audit: Audit,
):
    agent = await agent_service.restore_version(agent_id, org_id, version_number, user_id)
    if agent is None:
        raise NotFoundError("Agent or version not found")
    await fire_agent_updated(webhook_svc, org_id, agent_id, agent.name, ["restored_version"])
    await audit.log(
        action=Action.AGENT_UPDATED,
        resource_type="agent",
        resource_id=agent_id,
        payload={"restored_from": version_number},
        principal=user_data,
        request=request,
    )
    return agent_response(agent)


@router.delete("/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_agent(
    request: Request,
    agent_id: UUID,
    org_id: OrgId,
    user_data: AgentEditor,
    agent_service: AgentServiceDep,
    audit: Audit,
):
    """Delete an agent."""
    if not await agent_service.delete_agent(agent_id, org_id):
        raise _agent_not_found(agent_id)
    await audit.log(
        action=Action.AGENT_DELETED,
        resource_type="agent",
        resource_id=agent_id,
        principal=user_data,
        request=request,
    )


@router.post("/{agent_id}/set-default", response_model=AgentResponse)
async def set_default_agent(
    request: Request,
    agent_id: UUID,
    org_id: OrgId,
    user_data: AgentEditor,
    agent_service: AgentServiceDep,
    audit: Audit,
):
    """Set an agent as the default for the organization."""
    agent = await agent_service.set_default_agent(agent_id, org_id)
    if not agent:
        raise _agent_not_found(agent_id)
    await audit.log(
        action=Action.AGENT_SET_DEFAULT,
        resource_type="agent",
        resource_id=agent_id,
        principal=user_data,
        request=request,
    )
    return agent_response(agent)


# ── Public token CRUD (control plane, org-member auth) ───────────────────────

@router.post(
    "/{agent_id}/public-tokens",
    response_model=PublicTokenCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_public_token(
    agent_id: UUID,
    body: PublicTokenCreate,
    org_id: OrgId,
    tokens: PublicTokenServiceDep,
    _: AgentEditor,
):
    """Create a per-agent public token. The plaintext is returned exactly once."""
    token, plaintext = await tokens.create(
        agent_id, org_id, body.name, body.allowed_origins, body.rate_limit_per_min
    )
    return PublicTokenCreateResponse(
        **public_token_response(token).model_dump(), plaintext_token=plaintext
    )


@router.get("/{agent_id}/public-tokens", response_model=list[PublicTokenResponse])
async def list_public_tokens(_: AgentEditor, agent_id: UUID, org_id: OrgId, tokens: PublicTokenServiceDep):
    """List all public tokens for an agent (no plaintext, no hashes)."""
    return [public_token_response(t) for t in await tokens.list(agent_id, org_id)]


@router.delete("/{agent_id}/public-tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_public_token(
    agent_id: UUID,
    token_id: UUID,
    org_id: OrgId,
    tokens: PublicTokenServiceDep,
    _: AgentEditor,
):
    """Revoke a public token immediately. In-flight requests using it will receive 401."""
    await tokens.revoke(agent_id, token_id, org_id)


@router.get("/{agent_id}/draft", response_model=AgentConfigSnapshot, response_model_exclude_unset=True)
async def get_agent_draft(agent_id: UUID, org_id: OrgId, agent_service: AgentServiceDep):
    draft = await agent_service.get_draft(agent_id, org_id)
    if draft is None:
        raise NotFoundError("Draft not found")
    return draft


@router.put("/{agent_id}/draft", response_model=AgentConfigSnapshot, response_model_exclude_unset=True)
async def put_agent_draft(
    request: Request,
    agent_id: UUID,
    body: AgentConfigSnapshot,
    org_id: OrgId,
    user_data: AgentEditor,
    agent_service: AgentServiceDep,
    audit: Audit,
    run_on_change: RunOnChangeDep,
):
    try:
        draft = await agent_service.put_draft(
            agent_id, org_id, body.model_dump(mode="json", exclude_unset=True)
        )
    except ValueError as e:
        raise ValidationError(str(e))
    if draft is None:
        raise _agent_not_found(agent_id)
    await audit.log(
        action=Action.AGENT_UPDATED,
        resource_type="agent",
        resource_id=agent_id,
        payload={"draft": "saved"},
        principal=user_data,
        request=request,
    )
    await run_on_change.draft_saved(agent_id, org_id)
    return draft


@router.delete("/{agent_id}/draft", status_code=status.HTTP_204_NO_CONTENT)
async def delete_agent_draft(
    request: Request,
    agent_id: UUID,
    org_id: OrgId,
    user_data: AgentEditor,
    agent_service: AgentServiceDep,
    audit: Audit,
):
    if not await agent_service.delete_draft(agent_id, org_id):
        raise NotFoundError("Draft not found")
    await audit.log(
        action=Action.AGENT_UPDATED,
        resource_type="agent",
        resource_id=agent_id,
        payload={"draft": "discarded"},
        principal=user_data,
        request=request,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{agent_id}/draft/ship", response_model=AgentResponse)
async def ship_agent_draft(
    request: Request,
    agent_id: UUID,
    org_id: OrgId,
    user_id: UserId,
    user_data: AgentEditor,
    agent_service: AgentServiceDep,
    webhook_svc: WebhookServiceDep,
    audit: Audit,
    body: DraftShipRequest | None = None,
):
    try:
        agent = await agent_service.ship_draft(
            agent_id, org_id, user_id, note=body.note if body else None
        )
    except ValueError as e:
        raise ValidationError(str(e))
    if agent is None:
        raise NotFoundError("Agent or draft not found")
    await fire_agent_updated(webhook_svc, org_id, agent_id, agent.name, ["draft_shipped"])
    await audit.log(
        action=Action.AGENT_UPDATED,
        resource_type="agent",
        resource_id=agent_id,
        payload={"draft": "shipped"},
        principal=user_data,
        request=request,
    )
    return agent_response(agent)
