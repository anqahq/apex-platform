"""An API key never does more than its creator's current permissions allow."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

import apex.api.dependencies as deps
from apex.core.database import get_db
from apex.repositories.user_repository import MembershipRepository, UserRepository
from apex.services.role_service import RoleService
from apex.core.security import ROLE_PERMISSIONS, cap_scopes_by_creator, expand_permissions

ADMIN = ["*"]
BUILDER = expand_permissions(["agents:*", "knowledge:*", "tools:*", "connections:view"])
END_USER = expand_permissions(["chat:send", "chat:view_own"])


def test_star_key_of_a_non_admin_creator_shrinks_to_what_the_creator_can_do():
    assert cap_scopes_by_creator(["*"], ADMIN) == ["*"]
    assert set(cap_scopes_by_creator(["*"], BUILDER)) == {
        "agents:read", "agents:write", "knowledge:read", "knowledge:write",
    }
    assert cap_scopes_by_creator(["*"], END_USER) == ["chat:send"]


def test_star_key_of_a_legacy_org_admin_stays_star():
    legacy_admin = expand_permissions(ROLE_PERMISSIONS["org_admin"])
    assert cap_scopes_by_creator(["*"], legacy_admin) == ["*"]
    assert cap_scopes_by_creator(["*"], BUILDER) != ["*"]


def test_named_scopes_are_kept_only_when_the_creator_still_holds_them():
    assert cap_scopes_by_creator(["agents:write", "chat:send"], END_USER) == ["chat:send"]
    assert cap_scopes_by_creator(["agents:write"], []) == []


def _client(
    monkeypatch, scopes: list[str], creator: list[str] | None, *, owner_id=uuid4
) -> TestClient:
    key = SimpleNamespace(
        id=uuid4(), user_id=owner_id() if owner_id else None, organization_id=uuid4(), scopes=scopes,
        revoked_at=None, expires_at=None,
    )
    repo = MagicMock()
    repo.get_by_fast_hash = AsyncMock(return_value=key)
    repo.touch_last_used = AsyncMock()
    monkeypatch.setattr("apex.repositories.api_key_repository.ApiKeyRepository", lambda db: repo)
    monkeypatch.setattr(deps, "_creator_permissions", AsyncMock(return_value=creator))

    app = FastAPI()
    app.dependency_overrides[get_db] = lambda: MagicMock()

    @app.post("/tools")
    async def tools(_: dict = Depends(deps.require_permission("tools:create"))):
        return {}

    @app.post("/agents")
    async def agents(_: dict = Depends(deps.require_permission("agents:edit"))):
        return {}

    return TestClient(app)


AUTH = {"Authorization": "Bearer apex_test"}


@pytest.mark.parametrize("path,status", [("/tools", 200), ("/agents", 200)])
def test_star_key_of_an_admin_creator_keeps_full_access(monkeypatch, path, status):
    assert _client(monkeypatch, ["*"], ADMIN).post(path, headers=AUTH).status_code == status


def test_star_key_is_cut_down_when_the_creator_lost_the_role(monkeypatch):
    client = _client(monkeypatch, ["*"], END_USER)
    assert client.post("/tools", headers=AUTH).status_code == 403
    assert client.post("/agents", headers=AUTH).status_code == 403


def test_star_key_of_a_builder_keeps_agent_writes_but_not_tool_writes(monkeypatch):
    """No named scope maps to tools:*, so only a key of an admin (or a "*" of a "*" creator) writes tools."""
    client = _client(monkeypatch, ["*"], BUILDER)
    assert client.post("/agents", headers=AUTH).status_code == 200
    assert client.post("/tools", headers=AUTH).status_code == 403


def test_key_whose_creator_row_is_gone_is_unusable(monkeypatch):
    resp = _client(monkeypatch, ["*"], None).post("/tools", headers=AUTH)
    assert resp.status_code == 401
    assert "no longer an active member" in resp.json()["detail"]


def test_key_without_an_owner_is_unusable(monkeypatch):
    client = _client(monkeypatch, ["*"], ADMIN, owner_id=None)
    assert client.post("/tools", headers=AUTH).status_code == 401


def test_star_key_of_a_legacy_org_admin_reaches_tools(monkeypatch):
    legacy_admin = expand_permissions(ROLE_PERMISSIONS["org_admin"])
    assert _client(monkeypatch, ["*"], legacy_admin).post("/tools", headers=AUTH).status_code == 200


def _patch_repos(monkeypatch, user, member):
    """Patch the real repository classes (autospec), so a misnamed method fails here."""
    monkeypatch.setattr(UserRepository, "get", AsyncMock(return_value=user))
    monkeypatch.setattr(
        MembershipRepository, "get_active", AsyncMock(return_value=(object(), object()) if member else None)
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "user,member",
    [
        (None, True),
        (SimpleNamespace(is_active=False, is_super_admin=False), True),
        (SimpleNamespace(is_active=True, is_super_admin=False), False),
    ],
)
async def test_creator_must_be_an_active_user_with_an_active_membership(monkeypatch, user, member):
    _patch_repos(monkeypatch, user, member)
    assert await deps._creator_permissions(MagicMock(), uuid4(), uuid4()) is None


@pytest.mark.asyncio
async def test_active_super_admin_needs_no_membership(monkeypatch):
    _patch_repos(monkeypatch, SimpleNamespace(is_active=True, is_super_admin=True), False)
    assert await deps._creator_permissions(MagicMock(), uuid4(), uuid4()) == ["*"]


@pytest.mark.asyncio
async def test_active_member_gets_the_resolved_role_permissions(monkeypatch):
    _patch_repos(monkeypatch, SimpleNamespace(is_active=True, is_super_admin=False), True)
    monkeypatch.setattr(RoleService, "resolve_permissions", AsyncMock(return_value=END_USER))
    assert await deps._creator_permissions(MagicMock(), uuid4(), uuid4()) == END_USER


def test_star_key_stays_star_for_a_custom_role_that_copied_the_pre_evaluation_org_admin_set():
    from apex.core.security import ROLE_PERMISSIONS

    copied = [p for p in ROLE_PERMISSIONS["org_admin"] if not p.startswith("evaluation:")]
    assert cap_scopes_by_creator(["*"], copied) == ["*"]
