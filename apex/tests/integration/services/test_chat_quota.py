"""Integration tests for quota enforcement in chat_service."""

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
import fakeredis.aioredis as fakeredis

from apex.core.exceptions import QuotaExceeded
from apex.services.quota_service import QuotaService, _period


def _make_quota_repo(*, token_limit=None, request_limit=None):
    repo = AsyncMock()
    q = MagicMock()
    q.monthly_token_limit = token_limit
    q.monthly_request_limit = request_limit
    q.alert_threshold_pct = 80
    repo.get_by_org.return_value = q
    return repo, q


@pytest.mark.asyncio
async def test_check_raises_when_request_limit_exceeded():
    org = uuid4()
    repo, _ = _make_quota_repo(request_limit=5)
    redis = fakeredis.FakeRedis()
    svc = QuotaService(repo=repo, redis=redis)
    # Pre-fill counter to the limit
    await redis.set(f"quota:{org}:{_period()}:requests", 5)
    with pytest.raises(QuotaExceeded) as exc_info:
        await svc.check(org)
    assert "2" in exc_info.value.reset_at  # reset_at is an ISO date string


@pytest.mark.asyncio
async def test_record_increments_after_successful_call():
    org = uuid4()
    repo, _ = _make_quota_repo(token_limit=100_000)
    redis = fakeredis.FakeRedis()
    svc = QuotaService(repo=repo, redis=redis)
    await svc.record(org, 250)
    assert int(await redis.get(f"quota:{org}:{_period()}:tokens")) == 250
    assert int(await redis.get(f"quota:{org}:{_period()}:requests")) == 1


@pytest.mark.asyncio
async def test_org_counters_are_isolated():
    org_a, org_b = uuid4(), uuid4()
    repo, _ = _make_quota_repo(token_limit=100_000)
    redis = fakeredis.FakeRedis()
    svc = QuotaService(repo=repo, redis=redis)
    await svc.record(org_a, 100)
    await svc.record(org_a, 50)
    await svc.record(org_b, 999)
    assert int(await redis.get(f"quota:{org_a}:{_period()}:tokens")) == 150
    assert int(await redis.get(f"quota:{org_b}:{_period()}:tokens")) == 999


@pytest.mark.asyncio
async def test_check_passes_when_under_limit():
    org = uuid4()
    repo, _ = _make_quota_repo(token_limit=1000, request_limit=100)
    redis = fakeredis.FakeRedis()
    svc = QuotaService(repo=repo, redis=redis)
    await redis.set(f"quota:{org}:{_period()}:tokens", 500)
    await redis.set(f"quota:{org}:{_period()}:requests", 50)
    await svc.check(org)  # must not raise
