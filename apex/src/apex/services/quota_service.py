"""QuotaService — per-org monthly token and request quota enforcement."""

import logging
from datetime import datetime, timezone
from uuid import UUID

from redis.asyncio import Redis

from apex.core.exceptions import QuotaExceeded
from apex.repositories.org_quota_repository import OrgQuotaRepository

logger = logging.getLogger(__name__)


def _period() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m")


def _key(org_id: UUID, kind: str) -> str:
    return f"quota:{org_id}:{_period()}:{kind}"


def _seconds_to_month_end() -> int:
    now = datetime.now(timezone.utc)
    year, month = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
    first_next = datetime(year, month, 1, tzinfo=timezone.utc)
    return max(1, int((first_next - now).total_seconds()))


def _reset_at_iso() -> str:
    now = datetime.now(timezone.utc)
    year, month = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
    return f"{year}-{month:02d}-01T00:00:00Z"


class QuotaService:

    def __init__(
        self,
        repo: OrgQuotaRepository,
        redis: Redis,
        webhook_service=None,
    ) -> None:
        self.repo = repo
        self.redis = redis
        self.webhook_service = webhook_service

    async def check(self, org_id: UUID) -> None:
        """Raise QuotaExceeded if the org has hit a monthly limit."""
        q = await self.repo.get_by_org(org_id)
        if not q:
            return

        reset_at = _reset_at_iso()

        if q.monthly_token_limit is not None:
            val = await self.redis.get(_key(org_id, "tokens"))
            if val and int(val) >= q.monthly_token_limit:
                raise QuotaExceeded(reset_at)

        if q.monthly_request_limit is not None:
            val = await self.redis.get(_key(org_id, "requests"))
            if val and int(val) >= q.monthly_request_limit:
                raise QuotaExceeded(reset_at)

    async def record(self, org_id: UUID, tokens: int) -> None:
        """Increment org counters after a successful chat call."""
        ttl = _seconds_to_month_end()

        tokens_key = _key(org_id, "tokens")
        requests_key = _key(org_id, "requests")

        tokens_used = await self.redis.incrby(tokens_key, tokens)
        requests_used = await self.redis.incr(requests_key)

        # Set TTL on first write of the period (INCR returns 1 on creation).
        if tokens_used == tokens:
            await self.redis.expire(tokens_key, ttl)
        if requests_used == 1:
            await self.redis.expire(requests_key, ttl)

        await self._maybe_fire_threshold(org_id, tokens_used, requests_used, ttl)

    async def usage(self, org_id: UUID) -> dict:
        """Return current-period usage and limits for the org."""
        q = await self.repo.get_by_org(org_id)

        token_val = await self.redis.get(_key(org_id, "tokens"))
        request_val = await self.redis.get(_key(org_id, "requests"))

        return {
            "period": datetime.now(timezone.utc).strftime("%Y-%m"),
            "reset_at": _reset_at_iso(),
            "tokens_used": int(token_val) if token_val else 0,
            "requests_used": int(request_val) if request_val else 0,
            "monthly_token_limit": q.monthly_token_limit if q else None,
            "monthly_request_limit": q.monthly_request_limit if q else None,
            "alert_threshold_pct": q.alert_threshold_pct if q else 80,
        }

    async def _maybe_fire_threshold(
        self, org_id: UUID, tokens_used: int, requests_used: int, ttl: int
    ) -> None:
        if not self.webhook_service:
            return

        q = await self.repo.get_by_org(org_id)
        if not q:
            return

        period = _period()
        reset_at = _reset_at_iso()
        alert_pct = q.alert_threshold_pct

        checks = [
            ("tokens", tokens_used, q.monthly_token_limit),
            ("requests", requests_used, q.monthly_request_limit),
        ]
        for metric, used, limit in checks:
            if not limit:
                continue
            pct_used = (used / limit) * 100
            for threshold in sorted({alert_pct, 100}):
                if pct_used >= threshold:
                    fired_key = f"quota:{org_id}:{period}:fired:{metric}:{threshold}"
                    set_result = await self.redis.set(fired_key, 1, nx=True, ex=ttl)
                    if set_result:
                        await self.webhook_service.fire_event(
                            org_id=org_id,
                            event="quota.threshold_reached",
                            data={
                                "organization_id": str(org_id),
                                "metric": metric,
                                "pct": threshold,
                                "period": datetime.now(timezone.utc).strftime("%Y-%m"),
                                "reset_at": reset_at,
                            },
                        )
