"""Monitoring service — aggregates chat event data for the dashboard."""

from typing import Any
from uuid import UUID

from apex.repositories.chat_event_repository import ChatEventRepository


class MonitoringService:

    def __init__(self, chat_event_repo: ChatEventRepository, webhook_service=None):
        self.chat_event_repo = chat_event_repo
        self.webhook_service = webhook_service

    async def get_summary(
        self, organization_id: UUID, days: int = 7, include_replay: bool = False
    ) -> dict[str, Any]:
        return await self.chat_event_repo.get_summary(
            organization_id, days, include_replay
        )

    async def get_daily_usage(
        self, organization_id: UUID, days: int = 7, include_replay: bool = False
    ) -> list[dict[str, Any]]:
        return await self.chat_event_repo.get_daily_usage(
            organization_id, days, include_replay
        )

    async def get_tool_stats(
        self, organization_id: UUID, days: int = 7, include_replay: bool = False
    ) -> list[dict[str, Any]]:
        return await self.chat_event_repo.get_tool_stats(
            organization_id, days, include_replay
        )

    async def get_agent_breakdown(
        self, organization_id: UUID, days: int = 7, include_replay: bool = False
    ) -> list[dict[str, Any]]:
        return await self.chat_event_repo.get_agent_breakdown(
            organization_id, days, include_replay
        )

    async def check_error_rate_spike(
        self,
        organization_id: UUID,
        threshold: float = 0.20,
    ) -> None:
        """Fire monitoring.error_rate.spike if the 24h error rate exceeds threshold.

        Call this from a monitoring endpoint or background task — not on every request.
        """
        if not self.webhook_service:
            return
        summary = await self.get_summary(organization_id, days=1)
        total = summary.get("total_requests", 0)
        errors = summary.get("error_requests", 0)
        if total == 0:
            return
        error_rate = errors / total
        if error_rate >= threshold:
            await self.webhook_service.fire_event(
                org_id=organization_id,
                event="monitoring.error_rate.spike",
                data={
                    "error_rate": round(error_rate, 4),
                    "threshold": threshold,
                    "total_requests": total,
                    "error_requests": errors,
                    "window_days": 1,
                },
            )
