"""Repository for chat events (monitoring data)."""

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Integer, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from apex.models.chat_event import ChatEvent
from apex.repositories.base import BaseRepository


REPLAY_SOURCE = "replay"


def _window(
    organization_id: UUID, since: datetime, include_replay: bool
) -> list[ColumnElement[bool]]:
    """Filter for monitoring queries: one org, since a time, replay traffic only on request."""
    conditions = [ChatEvent.organization_id == organization_id, ChatEvent.created_at >= since]
    if not include_replay:
        conditions.append(or_(ChatEvent.source.is_(None), ChatEvent.source != REPLAY_SOURCE))
    return conditions


class ChatEventRepository(BaseRepository[ChatEvent]):

    def __init__(self, session: AsyncSession):
        super().__init__(ChatEvent, session)

    async def record(
        self,
        organization_id: UUID,
        agent_id: UUID,
        conversation_id: str | None,
        input_tokens: int | None,
        output_tokens: int | None,
        total_tokens: int | None,
        tool_names: list[str],
        duration_ms: int | None,
        success: bool,
        error_message: str | None = None,
        source: str | None = None,
        token_id: UUID | None = None,
    ) -> ChatEvent:
        return await self.create(
            organization_id=organization_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            tool_names=tool_names,
            tool_call_count=len(tool_names),
            duration_ms=duration_ms,
            success=success,
            error_message=error_message,
            source=source,
            token_id=token_id,
        )

    def _since(self, days: int) -> datetime:
        return datetime.now(timezone.utc) - timedelta(days=days)

    async def get_summary(self, organization_id: UUID, days: int = 7, include_replay: bool = False) -> dict[str, Any]:
        since = self._since(days)
        result = await self.session.execute(
            select(
                func.count(ChatEvent.id).label("total_requests"),
                func.coalesce(func.sum(ChatEvent.total_tokens), 0).label("total_tokens"),
                func.coalesce(func.sum(ChatEvent.input_tokens), 0).label("total_input_tokens"),
                func.coalesce(func.sum(ChatEvent.output_tokens), 0).label("total_output_tokens"),
                func.coalesce(func.avg(ChatEvent.duration_ms), 0).label("avg_latency_ms"),
                func.coalesce(
                    func.sum(func.cast(~ChatEvent.success, Integer)), 0
                ).label("error_count"),
            ).where(
                *_window(organization_id, since, include_replay),
            )
        )
        row = result.one()
        total = row.total_requests or 0
        return {
            "total_requests": total,
            "total_tokens": int(row.total_tokens),
            "total_input_tokens": int(row.total_input_tokens),
            "total_output_tokens": int(row.total_output_tokens),
            "avg_latency_ms": round(float(row.avg_latency_ms)),
            "error_count": int(row.error_count),
            "error_rate": round(int(row.error_count) / total, 4) if total else 0.0,
        }

    async def get_daily_usage(self, organization_id: UUID, days: int = 7, include_replay: bool = False) -> list[dict[str, Any]]:
        since = self._since(days)
        result = await self.session.execute(
            select(
                func.date_trunc("day", ChatEvent.created_at).label("day"),
                func.count(ChatEvent.id).label("requests"),
                func.coalesce(func.sum(ChatEvent.total_tokens), 0).label("tokens"),
            ).where(
                *_window(organization_id, since, include_replay),
            ).group_by(
                func.date_trunc("day", ChatEvent.created_at)
            ).order_by(
                func.date_trunc("day", ChatEvent.created_at)
            )
        )
        return [
            {
                "day": row.day.strftime("%Y-%m-%d"),
                "requests": row.requests,
                "tokens": int(row.tokens),
            }
            for row in result.all()
        ]

    async def get_tool_stats(self, organization_id: UUID, days: int = 7, include_replay: bool = False) -> list[dict[str, Any]]:
        since = self._since(days)
        result = await self.session.execute(
            select(ChatEvent.tool_names, ChatEvent.agent_id).where(
                *_window(organization_id, since, include_replay),
                ChatEvent.tool_call_count > 0,
            )
        )
        counts: dict[str, int] = {}
        for row in result.all():
            for name in (row.tool_names or []):
                counts[name] = counts.get(name, 0) + 1
        return sorted(
            [{"tool_name": k, "call_count": v} for k, v in counts.items()],
            key=lambda x: x["call_count"],
            reverse=True,
        )

    async def delete_older_than(self, org_id: UUID, cutoff: datetime, batch: int = 1000) -> int:
        total = 0
        while True:
            subq = (
                select(ChatEvent.id)
                .where(ChatEvent.organization_id == org_id, ChatEvent.created_at < cutoff)
                .limit(batch)
            )
            result = await self.session.execute(
                delete(ChatEvent).where(ChatEvent.id.in_(subq))
            )
            total += result.rowcount  # type: ignore[attr-defined]
            if result.rowcount == 0:  # type: ignore[attr-defined]
                break
        return total

    async def get_agent_breakdown(self, organization_id: UUID, days: int = 7, include_replay: bool = False) -> list[dict[str, Any]]:
        since = self._since(days)
        result = await self.session.execute(
            select(
                ChatEvent.agent_id,
                func.count(ChatEvent.id).label("requests"),
                func.coalesce(func.sum(ChatEvent.total_tokens), 0).label("tokens"),
                func.coalesce(func.avg(ChatEvent.duration_ms), 0).label("avg_latency_ms"),
            ).where(
                *_window(organization_id, since, include_replay),
            ).group_by(ChatEvent.agent_id)
        )
        return [
            {
                "agent_id": str(row.agent_id),
                "requests": row.requests,
                "tokens": int(row.tokens),
                "avg_latency_ms": round(float(row.avg_latency_ms)),
            }
            for row in result.all()
        ]
