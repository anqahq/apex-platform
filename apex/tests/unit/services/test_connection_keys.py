"""Stored-key resolution, rejected-key status and throttled last_used_at."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet

from apex.core.exceptions import ProviderAuthError
from apex.core.secret_box import encrypt
from apex.runtime.errors import ProviderError
from apex.services.connection_keys import (
    ConnectionKeyHealth, is_auth_failure, resolve_connection_key, should_touch_last_used,
)

ENC = Fernet.generate_key().decode()
KEY = "sk-" + "x" * 20
NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _conn(**over):
    base = dict(
        id=uuid4(), name="prod", provider="openai", connection_type="vendor_api",
        auth_type="stored", api_key_env_var=None, api_key_encrypted=encrypt(KEY, ENC), base_url=None,
        key_status="unknown", last_used_at=None,
    )
    return SimpleNamespace(**{**base, **over})


def test_stored_is_decrypted():
    assert resolve_connection_key(_conn(), ENC) == KEY


def test_stored_without_ciphertext_or_with_wrong_key_raises():
    with pytest.raises(ValueError, match="no stored API key"):
        resolve_connection_key(_conn(api_key_encrypted=None), ENC)
    with pytest.raises(ValueError, match="cannot be decrypted"):
        resolve_connection_key(_conn(), Fernet.generate_key().decode())


def test_env_and_none(monkeypatch):
    from apex.core.config import settings

    monkeypatch.setenv("MY_ENV_KEY", KEY)
    monkeypatch.setattr(settings, "apex_shared_key_env_vars", "MY_ENV_KEY")
    env = _conn(auth_type="env", api_key_env_var="MY_ENV_KEY", api_key_encrypted=None)
    assert resolve_connection_key(env, ENC) == KEY
    assert resolve_connection_key(_conn(auth_type="none", api_key_encrypted=None), ENC) is None


def test_auth_failure_detection():
    assert is_auth_failure(ProviderError("x", status_code=401))
    assert is_auth_failure(ProviderError("x", status_code=403))
    assert not is_auth_failure(ProviderError("x", status_code=429))
    assert not is_auth_failure(ValueError("x"))


def test_last_used_throttle():
    assert should_touch_last_used(_conn(), NOW)
    assert not should_touch_last_used(_conn(last_used_at=NOW - timedelta(seconds=30)), NOW)
    assert should_touch_last_used(_conn(last_used_at=NOW - timedelta(minutes=2)), NOW)
    assert should_touch_last_used(
        _conn(last_used_at=NOW - timedelta(seconds=5), key_status="rejected"), NOW
    )


class _Session:
    def __init__(self, log):
        self.log = log

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def commit(self):
        self.log.append("commit")


@pytest.fixture
def writes(monkeypatch):
    log: list = []

    class Repo:
        def __init__(self, session):
            pass

        async def update(self, id, **values):
            log.append(values)

    monkeypatch.setattr("apex.services.connection_keys.ConnectionRepository", Repo)
    return log


@pytest.mark.asyncio
async def test_mark_rejected_sets_status_and_returns_domain_error(writes):
    health = ConnectionKeyHealth(lambda: _Session(writes), clock=lambda: NOW)
    err = await health.mark_rejected(_conn())
    assert isinstance(err, ProviderAuthError)
    assert err.message == "The API key for connection prod was rejected by the provider"
    assert writes[0] == {"key_status": "rejected"} and "commit" in writes


@pytest.mark.asyncio
async def test_mark_used_is_throttled(writes):
    health = ConnectionKeyHealth(lambda: _Session(writes), clock=lambda: NOW)
    await health.mark_used(_conn(last_used_at=NOW - timedelta(seconds=10)))
    assert writes == []
    await health.mark_used(_conn(last_used_at=None))
    assert writes[0] == {"last_used_at": NOW, "key_status": "ok"}
