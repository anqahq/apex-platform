"""Agent CRUD endpoints."""

import asyncio
import logging
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import get_current_principal, require_enterprise
from apex.core.audit_actions import Action
from apex.services.audit_logger import AuditLogger, get_audit_logger
from apex.api.v1.schemas.agents import (
    AgentCreate, AgentResponse, AgentUpdate, AgentVersionResponse, ToolInfo,
    PublicTokenCreate, PublicTokenCreateResponse, PublicTokenResponse,
)
from apex.core.database import get_db
from apex.repositories.agent_public_token_repository import AgentPublicTokenRepository
from apex.repositories.agent_repository import AgentRepository
from apex.repositories.agent_version_repository import AgentVersionRepository
from apex.repositories.model_ref_repository import ModelRefRepository
from apex.repositories.tool_repository import AgentToolRepository, ToolRepository
from apex.repositories.webhook_repository import WebhookDeliveryRepository, WebhookRepository
from apex.services.agent_service import AgentService
from apex.jobs.enqueue import webhook_delivery_enqueuer
from apex.services.webhook_service import WebhookService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agents", tags=["agents"])

# Debug: Log router creation
logger.info("Agent router initialized")


def get_agent_service(db: AsyncSession = Depends(get_db)) -> AgentService:
    return AgentService(
        agent_repo=AgentRepository(db),
        tool_repo=ToolRepository(db),
        agent_tool_repo=AgentToolRepository(db),
        model_ref_repo=ModelRefRepository(db),
        version_repo=AgentVersionRepository(db),
    )


def get_webhook_service(request: Request, db: AsyncSession = Depends(get_db)) -> WebhookService | None:
    return WebhookService(
        webhook_repo=WebhookRepository(db),
        delivery_repo=WebhookDeliveryRepository(db),
        enqueue=webhook_delivery_enqueuer(db),
    )


def _agent_to_response(agent) -> AgentResponse:
    """Convert Agent model to AgentResponse schema."""
    return AgentResponse(
        id=agent.id,
        name=agent.name,
        description=agent.description,
        model_ref_id=agent.model_ref_id,
        model_ref=(  # type: ignore[arg-type]
            {
                "id": agent.model_ref.id,
                "name": agent.model_ref.name,
                "runtime_id": agent.model_ref.runtime_id,
                "connection": {
                    "id": agent.model_ref.connection.id,
                    "name": agent.model_ref.connection.name,
                    "provider": agent.model_ref.connection.provider,
                    "connection_type": agent.model_ref.connection.connection_type,
                },
            }
            if getattr(agent, "model_ref", None) and getattr(agent.model_ref, "connection", None)
            else None
        ),
        system_message=agent.system_message,
        max_iterations=agent.max_iterations,
        temperature=agent.temperature,
        max_tokens=agent.max_tokens,
        config=agent.config,
        is_default=agent.is_default,
        organization_id=agent.organization_id,
        tools=[
            ToolInfo(
                id=agent_tool.tool.id,
                name=agent_tool.tool.name,
                description=agent_tool.tool.description,
                tool_type=agent_tool.tool.tool_type,
            )
            for agent_tool in agent.agent_tools
        ],
        knowledge_base_ids=[
            agent_tool.tool.knowledge_base_id
            for agent_tool in agent.agent_tools
            if agent_tool.tool.knowledge_base_id is not None
        ],
        self_querying_enabled=agent.self_querying_enabled,
        accepted_mime_types=agent.accepted_mime_types,
        created_at=agent.created_at.isoformat(),
        updated_at=agent.updated_at.isoformat(),
    )


@router.post("", response_model=AgentResponse, status_code=status.HTTP_201_CREATED)
async def create_agent(
    request: Request,
    agent_data: AgentCreate,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
    agent_service: AgentService = Depends(get_agent_service),
    audit: AuditLogger = Depends(get_audit_logger),
):
    """Create a new agent.

    Args:
        agent_data: Agent creation data
        db: Database session
        user_data: Current user data from token
        agent_service: Agent service instance

    Returns:
        Created agent

    Raises:
        HTTPException: If validation fails or tool IDs are invalid
    """
    logger.info(
        f"Creating agent with data: name={agent_data.name}, model_ref_id={agent_data.model_ref_id}"
    )
    organization_id = UUID(user_data.get("org_id"))

    try:
        agent = await agent_service.create_agent(
            name=agent_data.name,
            organization_id=organization_id,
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
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )

    # Reload with tools
    reloaded = await agent_service.get_agent(agent.id, organization_id)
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
    return _agent_to_response(agent)


@router.get("", response_model=list[AgentResponse])
async def list_agents(
    skip: int = 0,
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
    agent_service: AgentService = Depends(get_agent_service),
):
    """List all agents for the organization.

    Args:
        skip: Number of records to skip
        limit: Maximum number of records to return
        db: Database session
        user_data: Current user data from token
        agent_service: Agent service instance

    Returns:
        List of agents
    """
    organization_id = UUID(user_data.get("org_id"))

    agents = await agent_service.list_agents(organization_id, skip=skip, limit=limit)

    # Load tools for each agent
    result = []
    for agent in agents:
        agent_with_tools = await agent_service.get_agent(agent.id, organization_id)
        if agent_with_tools:
            result.append(_agent_to_response(agent_with_tools))

    return result


@router.get("/default", response_model=AgentResponse)
async def get_default_agent(
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    """Get the default agent for the organization."""
    from sqlalchemy import select
    from apex.models.agent import Agent as AgentModel

    organization_id = UUID(user_data.get("org_id"))

    result = await db.execute(
        select(AgentModel)
        .where(AgentModel.organization_id == organization_id, AgentModel.is_default.is_(True))
    )
    agent = result.scalar_one_or_none()

    if not agent:
        result = await db.execute(
            select(AgentModel)
            .where(AgentModel.organization_id == organization_id)
            .order_by(AgentModel.updated_at.desc())
            .limit(1)
        )
        agent = result.scalar_one_or_none()

    if not agent:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No agents found for this organization")

    agent_service = get_agent_service(db)
    agent = await agent_service.get_agent(agent.id, organization_id)
    return _agent_to_response(agent)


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
async def get_agent(
    agent_id: UUID,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
    agent_service: AgentService = Depends(get_agent_service),
):
    """Get an agent by ID.

    Args:
        agent_id: Agent ID
        db: Database session
        user_data: Current user data from token
        agent_service: Agent service instance

    Returns:
        Agent details

    Raises:
        HTTPException: If agent not found or unauthorized
    """
    organization_id = UUID(user_data.get("org_id"))

    agent = await agent_service.get_agent(agent_id, organization_id)
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found",
        )

    return _agent_to_response(agent)


@router.put("/{agent_id}", response_model=AgentResponse)
async def update_agent(
    request: Request,
    agent_id: UUID,
    agent_data: AgentUpdate,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
    agent_service: AgentService = Depends(get_agent_service),
    webhook_svc: WebhookService | None = Depends(get_webhook_service),
    audit: AuditLogger = Depends(get_audit_logger),
):
    """Update an agent.

    Args:
        agent_id: Agent ID
        agent_data: Agent update data
        db: Database session
        user_data: Current user data from token
        agent_service: Agent service instance

    Returns:
        Updated agent

    Raises:
        HTTPException: If agent not found, unauthorized, or validation fails
    """
    organization_id = UUID(user_data.get("org_id"))
    sub = user_data.get("sub")
    user_id = UUID(sub) if sub else None

    before_agent = await agent_service.get_agent(agent_id, organization_id)
    before_snapshot = {"name": before_agent.name} if before_agent else {}

    try:
        update_kwargs: dict[str, Any] = dict(
            agent_id=agent_id,
            organization_id=organization_id,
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
        if "accepted_mime_types" in agent_data.model_fields_set:
            update_kwargs["accepted_mime_types"] = agent_data.accepted_mime_types
        if "self_querying_enabled" in agent_data.model_fields_set:
            update_kwargs["self_querying_enabled"] = agent_data.self_querying_enabled
        if "guardrail_config" in agent_data.model_fields_set:
            update_kwargs["guardrail_config"] = agent_data.guardrail_config
        if "pii_config" in agent_data.model_fields_set:
            update_kwargs["pii_config"] = agent_data.pii_config
        agent = await agent_service.update_agent(**update_kwargs)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )

    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found",
        )

    if webhook_svc:
        asyncio.create_task(webhook_svc.fire_event(
            org_id=organization_id,
            event="agent.updated",
            data={
                "agent_id": str(agent_id),
                "name": agent.name,
                "changed_fields": sorted(agent_data.model_fields_set),
            },
        ))

    await audit.log(
        action=Action.AGENT_UPDATED,
        resource_type="agent",
        resource_id=agent_id,
        payload={"before": before_snapshot, "after": {"name": agent.name}},
        principal=user_data,
        request=request,
    )
    return _agent_to_response(agent)


@router.get(
    "/{agent_id}/versions",
    response_model=list[AgentVersionResponse],
    dependencies=[Depends(require_enterprise)],
)
async def list_agent_versions(
    agent_id: UUID,
    user_data: dict = Depends(get_current_principal),
    agent_service: AgentService = Depends(get_agent_service),
):
    organization_id = UUID(user_data.get("org_id"))
    versions = await agent_service.list_versions(agent_id, organization_id)
    if versions is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Agent {agent_id} not found")
    return [
        AgentVersionResponse(
            id=v.id,
            agent_id=v.agent_id,
            version_number=v.version_number,
            created_by_user_id=v.created_by_user_id,
            config=v.config,
            note=v.note,
            created_at=v.created_at.isoformat(),
        )
        for v in versions
    ]


@router.get(
    "/{agent_id}/versions/{version_number}",
    response_model=AgentVersionResponse,
    dependencies=[Depends(require_enterprise)],
)
async def get_agent_version(
    agent_id: UUID,
    version_number: int,
    user_data: dict = Depends(get_current_principal),
    agent_service: AgentService = Depends(get_agent_service),
):
    organization_id = UUID(user_data.get("org_id"))
    version = await agent_service.get_version(agent_id, organization_id, version_number)
    if version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Version not found")
    return AgentVersionResponse(
        id=version.id,
        agent_id=version.agent_id,
        version_number=version.version_number,
        created_by_user_id=version.created_by_user_id,
        config=version.config,
        note=version.note,
        created_at=version.created_at.isoformat(),
    )


@router.post(
    "/{agent_id}/versions/{version_number}/restore",
    response_model=AgentResponse,
    dependencies=[Depends(require_enterprise)],
)
async def restore_agent_version(
    request: Request,
    agent_id: UUID,
    version_number: int,
    user_data: dict = Depends(get_current_principal),
    agent_service: AgentService = Depends(get_agent_service),
    audit: AuditLogger = Depends(get_audit_logger),
):
    organization_id = UUID(user_data.get("org_id"))
    sub = user_data.get("sub")
    user_id = UUID(sub) if sub else None

    agent = await agent_service.restore_version(agent_id, organization_id, version_number, user_id)
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent or version not found")

    await audit.log(
        action=Action.AGENT_UPDATED,
        resource_type="agent",
        resource_id=agent_id,
        payload={"restored_from": version_number},
        principal=user_data,
        request=request,
    )
    return _agent_to_response(agent)


@router.delete("/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_agent(
    request: Request,
    agent_id: UUID,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
    agent_service: AgentService = Depends(get_agent_service),
    audit: AuditLogger = Depends(get_audit_logger),
):
    """Delete an agent.

    Args:
        agent_id: Agent ID
        db: Database session
        user_data: Current user data from token
        agent_service: Agent service instance

    Raises:
        HTTPException: If agent not found or unauthorized
    """
    organization_id = UUID(user_data.get("org_id"))

    deleted = await agent_service.delete_agent(agent_id, organization_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found",
        )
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
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
    audit: AuditLogger = Depends(get_audit_logger),
):
    """Set an agent as the default for the organization."""
    from sqlalchemy import select, update as sql_update
    from apex.models.agent import Agent as AgentModel

    organization_id = UUID(user_data.get("org_id"))

    result = await db.execute(
        select(AgentModel)
        .where(AgentModel.id == agent_id, AgentModel.organization_id == organization_id)
    )
    agent = result.scalar_one_or_none()
    if not agent:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Agent {agent_id} not found")

    await db.execute(
        sql_update(AgentModel)
        .where(AgentModel.organization_id == organization_id, AgentModel.id != agent_id)
        .values(is_default=False)
    )
    agent.is_default = True
    await db.commit()
    await db.refresh(agent)

    agent_service = get_agent_service(db)
    agent = await agent_service.get_agent(agent_id, organization_id)
    await audit.log(
        action=Action.AGENT_SET_DEFAULT,
        resource_type="agent",
        resource_id=agent_id,
        principal=user_data,
        request=request,
    )
    return _agent_to_response(agent)


# ── Public token CRUD (control plane, org-member auth) ───────────────────────

def _token_to_response(token) -> PublicTokenResponse:
    return PublicTokenResponse(
        id=token.id,
        agent_id=token.agent_id,
        name=token.name,
        token_prefix=token.token_prefix,
        allowed_origins=token.allowed_origins or [],
        rate_limit_per_min=token.rate_limit_per_min,
        enabled=token.enabled,
        last_used_at=token.last_used_at.isoformat() if token.last_used_at else None,
        revoked_at=token.revoked_at.isoformat() if token.revoked_at else None,
        created_at=token.created_at.isoformat(),
    )


@router.post(
    "/{agent_id}/public-tokens",
    response_model=PublicTokenCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_public_token(
    agent_id: UUID,
    body: PublicTokenCreate,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    """Create a per-agent public token. The plaintext is returned exactly once."""
    organization_id = UUID(user_data.get("org_id"))
    agent_repo = AgentRepository(db)
    agent = await agent_repo.get(agent_id)
    if not agent or agent.organization_id != organization_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    token_repo = AgentPublicTokenRepository(db)
    token, plaintext = await token_repo.create_token(
        agent_id=agent_id,
        organization_id=organization_id,
        name=body.name,
        allowed_origins=body.allowed_origins,
        rate_limit_per_min=body.rate_limit_per_min,
    )
    return PublicTokenCreateResponse(**_token_to_response(token).model_dump(), plaintext_token=plaintext)


@router.get("/{agent_id}/public-tokens", response_model=list[PublicTokenResponse])
async def list_public_tokens(
    agent_id: UUID,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    """List all public tokens for an agent (no plaintext, no hashes)."""
    organization_id = UUID(user_data.get("org_id"))
    agent_repo = AgentRepository(db)
    agent = await agent_repo.get(agent_id)
    if not agent or agent.organization_id != organization_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    token_repo = AgentPublicTokenRepository(db)
    tokens = await token_repo.list_by_agent(agent_id)
    return [_token_to_response(t) for t in tokens]


@router.delete("/{agent_id}/public-tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_public_token(
    agent_id: UUID,
    token_id: UUID,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
):
    """Revoke a public token immediately. In-flight requests using it will receive 401."""
    organization_id = UUID(user_data.get("org_id"))
    token_repo = AgentPublicTokenRepository(db)
    token = await token_repo.get(token_id)
    if not token or token.agent_id != agent_id or token.organization_id != organization_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Token not found")
    await token_repo.revoke(token_id)
