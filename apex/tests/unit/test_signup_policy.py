"""Self-registration switch: effective value, first-user bootstrap, closed-signup behaviour."""

import secrets
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apex.api.error_handlers import register_error_handlers
from apex.api.providers import get_auth_service
from apex.api.v1.routes.auth import router as auth_router
from apex.api.v1.routes.meta import router as meta_router
from apex.core.config import Settings
from apex.core.signup import SIGNUP_CLOSED_MESSAGE, effective_allow_signup
from apex.services.auth_service import AuthService


@pytest.mark.parametrize(
    ("explicit", "environment", "expected"),
    [
        (True, "production", True),
        (False, "development", False),
        (False, "test", False),
        (None, "development", True),
        (None, "test", True),
        (None, "production", False),
        (None, "staging", False),
    ],
)
def test_effective_allow_signup(explicit, environment, expected):
    assert effective_allow_signup(explicit, environment) is expected


def test_settings_read_apex_allow_signup(monkeypatch):
    monkeypatch.setenv("APEX_ALLOW_SIGNUP", "false")
    assert Settings(_env_file=None).allow_signup is False
    monkeypatch.delenv("APEX_ALLOW_SIGNUP")
    assert Settings(_env_file=None).allow_signup is None


def _service(*, allow_signup: bool, users_exist: bool, invited=None) -> AuthService:
    org = SimpleNamespace(id=uuid4(), name="Acme", slug="acme")
    member = SimpleNamespace(
        role="end_user", organization_id=org.id, user_id=uuid4(), is_active=False, pending=True, invite_token="t"
    )
    users = MagicMock()
    users.any_exists = AsyncMock(return_value=users_exist)
    users.lock_signup = AsyncMock()
    users.get_by_email = AsyncMock(return_value=None)
    users.find_by_email_ci = AsyncMock(return_value=[])
    users.add = AsyncMock(side_effect=lambda u: setattr(u, "id", uuid4()) or u)
    users.get = AsyncMock(return_value=invited)
    memberships = MagicMock()
    memberships.add_organization = AsyncMock(return_value=org)
    memberships.add = AsyncMock(return_value=member)
    memberships.first_active = AsyncMock(return_value=(member, org))
    memberships.get_active = AsyncMock(return_value=(member, org))
    memberships.get_by_invite_token = AsyncMock(return_value=(member, org) if invited else None)
    role_repo = MagicMock(seed_builtins=AsyncMock(), get_by_name=AsyncMock(return_value=None))
    role_service = MagicMock(resolve_permissions=AsyncMock(return_value=[]))
    return AuthService(
        session=MagicMock(commit=AsyncMock()),
        users=users,
        memberships=memberships,
        sso_configs=MagicMock(forced_org_ids=AsyncMock(return_value=set())),
        role_repo=role_repo,
        role_service=role_service,
        refresh_tokens=MagicMock(issue=AsyncMock(return_value="r")),
        throttle=MagicMock(),
        allow_signup=allow_signup,
    )


def _client(service: AuthService) -> TestClient:
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(meta_router, prefix="/api/v1")
    app.dependency_overrides[get_auth_service] = lambda: service
    return TestClient(app)


def _register(client: TestClient):
    return client.post(
        "/api/v1/auth/register",
        json={"email": "a@example.com", "password": secrets.token_urlsafe(12)},
    )


def test_register_403_when_closed_and_users_exist():
    resp = _register(_client(_service(allow_signup=False, users_exist=True)))
    assert resp.status_code == 403
    assert SIGNUP_CLOSED_MESSAGE in resp.text


def test_register_allowed_when_no_users_exist():
    service = _service(allow_signup=False, users_exist=False)
    assert _register(_client(service)).status_code == 201
    service.users.lock_signup.assert_awaited_once()


def test_register_allowed_when_open():
    assert _register(_client(_service(allow_signup=True, users_exist=True))).status_code == 201


@pytest.mark.asyncio
async def test_accept_invite_works_when_closed():
    invited = SimpleNamespace(id=uuid4(), email="i@example.com", name="I", is_super_admin=False,
                              is_active=False, password_hash="x")
    service = _service(allow_signup=False, users_exist=True, invited=invited)
    session = await service.accept_invite("t", secrets.token_urlsafe(12))
    assert invited.is_active and session.access_token
    service.users.lock_signup.assert_not_awaited()


@pytest.mark.asyncio
async def test_invite_works_when_closed():
    service = _service(allow_signup=False, users_exist=True)
    result, _ = await service.invite(SimpleNamespace(id=uuid4()), uuid4(), "n@example.com", None)
    assert result.invite_token
    service.users.lock_signup.assert_not_awaited()


@pytest.mark.parametrize(
    ("allow", "exist", "expected"),
    [(False, True, False), (False, False, True), (True, True, True)],
)
def test_meta_signup_open(allow, exist, expected):
    resp = _client(_service(allow_signup=allow, users_exist=exist)).get("/api/v1/meta/features")
    assert resp.json()["signup_open"] is expected
