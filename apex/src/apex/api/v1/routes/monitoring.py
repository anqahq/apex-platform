"""Monitoring/metrics endpoints."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import get_current_principal
from apex.core.database import get_db
from apex.repositories.chat_event_repository import ChatEventRepository
from apex.services.monitoring_service import MonitoringService

router = APIRouter(prefix="/monitoring", tags=["monitoring"])


def get_monitoring_service(db: AsyncSession = Depends(get_db)) -> MonitoringService:
    return MonitoringService(ChatEventRepository(db))


@router.get("/summary")
async def get_summary(
    days: int = Query(default=7, ge=1, le=90),
    include_replay: bool = Query(default=False, description="Include suite replay traffic"),
    user_data: dict = Depends(get_current_principal),
    service: MonitoringService = Depends(get_monitoring_service),
):
    org_id = user_data["org_id"]
    return await service.get_summary(org_id, days, include_replay)


@router.get("/usage")
async def get_daily_usage(
    days: int = Query(default=7, ge=1, le=90),
    include_replay: bool = Query(default=False, description="Include suite replay traffic"),
    user_data: dict = Depends(get_current_principal),
    service: MonitoringService = Depends(get_monitoring_service),
):
    org_id = user_data["org_id"]
    return await service.get_daily_usage(org_id, days, include_replay)


@router.get("/tools")
async def get_tool_stats(
    days: int = Query(default=7, ge=1, le=90),
    include_replay: bool = Query(default=False, description="Include suite replay traffic"),
    user_data: dict = Depends(get_current_principal),
    service: MonitoringService = Depends(get_monitoring_service),
):
    org_id = user_data["org_id"]
    return await service.get_tool_stats(org_id, days, include_replay)


@router.get("/agents")
async def get_agent_breakdown(
    days: int = Query(default=7, ge=1, le=90),
    include_replay: bool = Query(default=False, description="Include suite replay traffic"),
    user_data: dict = Depends(get_current_principal),
    service: MonitoringService = Depends(get_monitoring_service),
):
    org_id = user_data["org_id"]
    return await service.get_agent_breakdown(org_id, days, include_replay)
