"""Unit tests for AuditLogger."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from apex.core.client_ip import get_client_ip
from apex.services.audit_logger import AuditLogger


# ── helpers ──────────────────────────────────────────────────────────────────

def _make_request(*, forwarded_for: str | None = None, client_host: str | None = "1.2.3.4"):
    req = MagicMock()
    req.headers = {}
    if forwarded_for:
        req.headers = {"x-forwarded-for": forwarded_for, "user-agent": "pytest/1"}
    else:
        req.headers = {"user-agent": "pytest/1"}
    req.client = MagicMock()
    req.client.host = client_host
    return req


def _make_principal(*, role: str = "org_admin") -> dict:
    return {
        "_auth": "jwt",
        "sub": str(uuid4()),
        "email": "admin@example.com",
        "org_id": str(uuid4()),
    }


# ── tests ─────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_log_writes_expected_row():
    repo = AsyncMock()
    logger = AuditLogger(repo)
    principal = _make_principal()
    request = _make_request()

    await logger.log(
        action="agent.created",
        resource_type="agent",
        resource_id=uuid4(),
        payload={"after": {"name": "Test"}},
        principal=principal,
        request=request,
    )

    repo.create.assert_awaited_once()
    call_kwargs = repo.create.call_args.kwargs
    assert call_kwargs["action"] == "agent.created"
    assert call_kwargs["resource_type"] == "agent"
    assert call_kwargs["user_email"] == "admin@example.com"
    assert call_kwargs["payload"] == {"after": {"name": "Test"}}


@pytest.mark.asyncio
async def test_log_swallows_repo_exception():
    repo = AsyncMock()
    repo.create.side_effect = RuntimeError("db is dead")
    logger = AuditLogger(repo)

    # Must not raise — the caller's mutation already committed.
    await logger.log(
        action="agent.deleted",
        resource_type="agent",
        principal=_make_principal(),
        request=_make_request(),
    )


@pytest.mark.asyncio
async def test_log_api_key_principal():
    repo = AsyncMock()
    logger = AuditLogger(repo)
    principal = {
        "_auth": "api_key",
        "_api_key_id": "abc-123",
        "sub": "",
        "org_id": str(uuid4()),
    }

    await logger.log(
        action="agent.created",
        resource_type="agent",
        principal=principal,
        request=_make_request(),
    )

    call_kwargs = repo.create.call_args.kwargs
    assert call_kwargs["user_id"] is None
    assert call_kwargs["user_email"] == "apikey:abc-123"


def test_client_ip_ignores_forwarded_for_from_untrusted_peer():
    req = _make_request(forwarded_for="10.0.0.1, 172.16.0.1", client_host="9.8.7.6")
    assert getget_client_ip(req) == "9.8.7.6"


def test_client_ip_falls_back_to_client_host():
    req = _make_request(client_host="9.8.7.6")
    assert get_client_ip(req) == "9.8.7.6"
