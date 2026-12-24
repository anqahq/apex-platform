"""Agent schedule CRUD endpoints."""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import get_current_principal
from apex.api.v1.schemas.schedules import ScheduleCreate, ScheduleResponse, ScheduleUpdate
from apex.core.database import get_db
from apex.repositories.agent_repository import AgentRepository
from apex.repositories.schedule_repository import ScheduleRepository
from apex.services.schedule_service import ScheduleService

logger = logging.getLogger(__name__)

router = APIRouter(tags=["schedules"])


def _get_service(db: AsyncSession = Depends(get_db)) -> ScheduleService:
    return ScheduleService(ScheduleRepository(db))


async def _resolve_agent(
    agent_id: UUID,
    organization_id: UUID,
    db: AsyncSession,
) -> None:
    """Verify agent exists and belongs to the caller's org. Raises 404 otherwise."""
    agent = await AgentRepository(db).get(agent_id)
    if not agent or agent.organization_id != organization_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")


@router.get("/{agent_id}/schedules", response_model=list[ScheduleResponse])
async def list_schedules(
    agent_id: UUID,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
    svc: ScheduleService = Depends(_get_service),
):
    organization_id = UUID(user_data["org_id"])
    await _resolve_agent(agent_id, organization_id, db)
    return await svc.list_for_agent(agent_id, organization_id)


@router.post("/{agent_id}/schedules", response_model=ScheduleResponse, status_code=status.HTTP_201_CREATED)
async def create_schedule(
    agent_id: UUID,
    body: ScheduleCreate,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
    svc: ScheduleService = Depends(_get_service),
):
    organization_id = UUID(user_data["org_id"])
    await _resolve_agent(agent_id, organization_id, db)
    try:
        return await svc.create(agent_id, organization_id, body)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get("/{agent_id}/schedules/{schedule_id}", response_model=ScheduleResponse)
async def get_schedule(
    agent_id: UUID,
    schedule_id: UUID,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
    svc: ScheduleService = Depends(_get_service),
):
    organization_id = UUID(user_data["org_id"])
    await _resolve_agent(agent_id, organization_id, db)
    try:
        return await svc.get(schedule_id, organization_id)
    except LookupError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")


@router.patch("/{agent_id}/schedules/{schedule_id}", response_model=ScheduleResponse)
async def update_schedule(
    agent_id: UUID,
    schedule_id: UUID,
    body: ScheduleUpdate,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
    svc: ScheduleService = Depends(_get_service),
):
    organization_id = UUID(user_data["org_id"])
    await _resolve_agent(agent_id, organization_id, db)
    try:
        return await svc.update(schedule_id, organization_id, body)
    except LookupError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.delete("/{agent_id}/schedules/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_schedule(
    agent_id: UUID,
    schedule_id: UUID,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(get_current_principal),
    svc: ScheduleService = Depends(_get_service),
):
    organization_id = UUID(user_data["org_id"])
    await _resolve_agent(agent_id, organization_id, db)
    try:
        await svc.delete(schedule_id, organization_id)
    except LookupError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")
