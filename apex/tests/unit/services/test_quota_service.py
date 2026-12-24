"""Unit tests for QuotaService (fakeredis)."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
import fakeredis.aioredis as fakeredis

from apex.core.exceptions import QuotaExceeded
from apex.services.quota_service import QuotaService, _reset_at_iso


def _make_quota(*, token_limit=None, request_limit=None, alert_pct=80):
    q = MagicMock()
    q.monthly_token_limit = token_limit
    q.monthly_request_limit = request_limit
    q.alert_threshold_pct = alert_pct
    return q


def _make_svc(quota_row, webhook_service=None):
    repo = AsyncMock()
    repo.get_by_org.return_value = quota_row
    redis = fakeredis.FakeRedis()
    return QuotaService(repo=repo, redis=redis, webhook_service=webhook_service), redis


# ── check ─────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_check_no_quota_row_passes():
    svc, _ = _make_svc(quota_row=None)
    await svc.check(uuid4())  # must not raise


@pytest.mark.asyncio
async def test_check_unlimited_passes():
    svc, _ = _make_svc(_make_quota())
    await svc.check(uuid4())


@pytest.mark.asyncio
async def test_check_under_token_limit_passes():
    org = uuid4()
    svc, redis = _make_svc(_make_quota(token_limit=1000))
    await redis.set(f"quota:{org}:{__import__('datetime').datetime.utcnow().strftime('%Y%m')}:tokens", 999)
    await svc.check(org)


@pytest.mark.asyncio
async def test_check_at_token_limit_raises():
    org = uuid4()
    svc, redis = _make_svc(_make_quota(token_limit=1000))
    from apex.services.quota_service import _period
    await redis.set(f"quota:{org}:{_period()}:tokens", 1000)
    with pytest.raises(QuotaExceeded) as exc_info:
        await svc.check(org)
    assert exc_info.value.reset_at == _reset_at_iso()


@pytest.mark.asyncio
async def test_check_at_request_limit_raises():
    org = uuid4()
    svc, redis = _make_svc(_make_quota(request_limit=500))
    from apex.services.quota_service import _period
    await redis.set(f"quota:{org}:{_period()}:requests", 500)
    with pytest.raises(QuotaExceeded):
        await svc.check(org)


# ── record ────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_record_increments_counters():
    org = uuid4()
    svc, redis = _make_svc(_make_quota(token_limit=10_000))
    await svc.record(org, 100)
    await svc.record(org, 50)
    from apex.services.quota_service import _period
    assert int(await redis.get(f"quota:{org}:{_period()}:tokens")) == 150
    assert int(await redis.get(f"quota:{org}:{_period()}:requests")) == 2


@pytest.mark.asyncio
async def test_record_sets_month_end_ttl():
    org = uuid4()
    svc, redis = _make_svc(_make_quota(token_limit=10_000))
    await svc.record(org, 1)
    from apex.services.quota_service import _period, _seconds_to_month_end
    ttl = await redis.ttl(f"quota:{org}:{_period()}:tokens")
    assert 0 < ttl <= _seconds_to_month_end()


@pytest.mark.asyncio
async def test_threshold_webhook_fires_once_at_80_and_100():
    org = uuid4()
    webhook_svc = AsyncMock()
    quota = _make_quota(token_limit=100, alert_pct=80)
    repo = AsyncMock()
    repo.get_by_org.return_value = quota
    redis = fakeredis.FakeRedis()
    svc = QuotaService(repo=repo, redis=redis, webhook_service=webhook_svc)

    # Cross 80%: 81 tokens
    await svc.record(org, 81)
    assert webhook_svc.fire_event.call_count == 1
    event_call = webhook_svc.fire_event.call_args
    assert event_call.kwargs["event"] == "quota.threshold_reached"
    assert event_call.kwargs["data"]["pct"] == 80

    # Record again below 100% — no new fires
    await svc.record(org, 1)
    assert webhook_svc.fire_event.call_count == 1

    # Cross 100%: bring total to 101
    await svc.record(org, 19)
    assert webhook_svc.fire_event.call_count == 2
    event_call = webhook_svc.fire_event.call_args
    assert event_call.kwargs["data"]["pct"] == 100

    # Fire again — de-dup prevents re-firing
    await svc.record(org, 10)
    assert webhook_svc.fire_event.call_count == 2


@pytest.mark.asyncio
async def test_threshold_no_webhook_service_does_not_raise():
    org = uuid4()
    svc, _ = _make_svc(_make_quota(token_limit=100))
    await svc.record(org, 101)  # over limit, but no webhook_service — must not raise
