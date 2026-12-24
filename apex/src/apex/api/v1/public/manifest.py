"""Public manifest endpoint — returns the public-safe agent surface."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import AgentSession, get_agent_session
from apex.api.v1.schemas.public import PublicAgentManifest
from apex.core.database import get_db
from apex.repositories.agent_repository import AgentRepository

router = APIRouter(tags=["public"])


@router.get("/agents/{agent_id}/manifest", response_model=PublicAgentManifest)
async def get_agent_manifest(
    agent_id: UUID,
    session: AgentSession = Depends(get_agent_session),
    db: AsyncSession = Depends(get_db),
):
    """Return the public-safe surface of an agent.

    The token must be scoped to the requested agent_id — a token for Agent A
    cannot peek at Agent B's manifest.

    Never exposes system message, tool config, guardrail config, or credentials.
    """
    if session.agent_id != agent_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Token is not authorised for this agent",
        )

    repo = AgentRepository(db)
    agent = await repo.get(agent_id)
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent not found",
        )

    mime_types = agent.accepted_mime_types or []
    return PublicAgentManifest(
        agent_id=agent.id,
        name=agent.name,
        description=agent.description,
        accepted_mime_types=mime_types,
        attachments_enabled=bool(mime_types),
    )
