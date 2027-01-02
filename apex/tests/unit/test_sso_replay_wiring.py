"""Replay guard wiring and TTL choice."""

import time
from types import SimpleNamespace
from unittest.mock import MagicMock

from apex.api.providers import get_auth_service
from apex.services.auth_service import _replay_ttl


def test_auth_service_gets_the_app_redis_as_replay_guard():
    redis = object()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=redis)))

    service = get_auth_service(request, MagicMock())

    assert service.assertion_replay.redis is redis


def test_replay_ttl_follows_not_on_or_after_else_a_day():
    assert _replay_ttl(None) == 86400
    assert 400 <= _replay_ttl(time.time() + 120) <= 420
    assert _replay_ttl(time.time() - 3600) == 300
    assert _replay_ttl(time.time() + 10**9) == 7 * 86400
