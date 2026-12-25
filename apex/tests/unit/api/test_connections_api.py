"""Connections API: permissions, write-only key, refusal without APEX_ENCRYPTION_KEY, delete 409."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apex.api.dependencies import get_current_principal
from apex.api.error_handlers import register_error_handlers
from apex.api.v1.routes.connections import get_connection_service, router
from apex.core.secret_box import decrypt
from apex.core.security import get_role_permissions
from apex.services.audit_logger import get_audit_logger
from apex.services.connection_service import ConnectionService

CONN_ID = uuid4()
ORG_ID = uuid4()
ENC_KEY = Fernet.generate_key().decode()
FAKE_KEY = "sk-" + "x" * 20


def _conn(**over):
    now = datetime.now(timezone.utc)
    base = dict(
        id=CONN_ID, name="c", connection_type="vendor_api", provider="openai", base_url=None,
        auth_type="stored", api_key_env_var=None, api_key_encrypted="CIPHERTEXT",
        api_key_last4=FAKE_KEY[-4:], key_updated_at=now, key_updated_by=None, last_used_at=None,
        key_status="unknown", config={}, organization_id=ORG_ID, created_at=now, updated_at=now,
    )
    return SimpleNamespace(**{**base, **over})


class FakeRepo:
    def __init__(self, existing=None, agents=()):
        self.created: dict = {}
        self.existing = existing
        self.agents = list(agents)
        self.deleted = False

    async def create(self, **kw):
        self.created = kw
        return _conn(**{k: v for k, v in kw.items()})

    async def get_for_org(self, id, org):
        return self.existing

    async def update(self, id, **kw):
        return _conn(**kw)

    async def agent_names_using(self, id):
        return self.agents

    async def delete(self, id):
        self.deleted = True
        return True

    async def get_by_organization(self, org, skip=0, limit=100):
        return [_conn()]


def _client(role_or_perms, repo=None, encryption_key=ENC_KEY):
    perms = get_role_permissions(role_or_perms) if isinstance(role_or_perms, str) else role_or_perms
    repo = repo or FakeRepo(existing=_conn())
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(router)
    principal = {"_auth": "jwt", "permissions": perms, "org_id": str(ORG_ID), "sub": str(uuid4())}
    app.dependency_overrides[get_current_principal] = lambda: principal
    app.dependency_overrides[get_audit_logger] = lambda: MagicMock(log=AsyncMock())
    app.dependency_overrides[get_connection_service] = lambda: ConnectionService(
        repo,
        encryption_key=lambda: encryption_key,
        shared_key_env_vars=lambda: frozenset({"OPENAI_API_KEY"}),
        resolver=lambda host: ["93.184.216.34"],
    )
    return TestClient(app, raise_server_exceptions=False), repo


CREATE_BODY = {
    "name": "c", "connection_type": "vendor_api", "provider": "openai",
    "auth_type": "stored", "api_key": FAKE_KEY,
}
WRITE_CALLS = [
    ("post", "/connections", CREATE_BODY),
    ("put", f"/connections/{CONN_ID}", {"name": "n"}),
    ("delete", f"/connections/{CONN_ID}", None),
    ("post", "/connections/test", {"provider": "openai", "api_key": FAKE_KEY}),
    ("post", f"/connections/{CONN_ID}/test", None),
]
VIEW_CALLS = [("get", "/connections"), ("get", f"/connections/{CONN_ID}")]


@pytest.mark.parametrize("role", ["agent_builder", "content_manager", "analyst"])
@pytest.mark.parametrize("method,path,body", WRITE_CALLS)
def test_non_admin_roles_cannot_manage(role, method, path, body):
    client, _ = _client(role)
    resp = getattr(client, method)(path, **({"json": body} if body else {}))
    assert resp.status_code == 403


@pytest.mark.parametrize("role", ["agent_builder", "content_manager", "analyst", "org_admin"])
@pytest.mark.parametrize("method,path", VIEW_CALLS)
def test_viewers_can_list_and_get(role, method, path):
    client, _ = _client(role)
    resp = getattr(client, method)(path)
    assert resp.status_code == 200
    assert FAKE_KEY not in resp.text and "CIPHERTEXT" not in resp.text


def test_end_user_cannot_view():
    client, _ = _client("end_user")
    assert client.get("/connections").status_code == 403


def test_org_admin_has_manage():
    assert "connections:manage" in get_role_permissions("org_admin")
    assert "connections:manage" not in get_role_permissions("agent_builder")


def test_create_stores_ciphertext_and_never_returns_key():
    client, repo = _client("org_admin", FakeRepo())
    resp = client.post("/connections", json=CREATE_BODY)
    assert resp.status_code == 201
    body = resp.json()
    assert FAKE_KEY not in resp.text
    assert "api_key" not in body and "api_key_encrypted" not in body
    assert body["api_key_last4"] == FAKE_KEY[-4:]
    assert body["auth_type"] == "stored"
    stored = repo.created["api_key_encrypted"]
    assert stored != FAKE_KEY and decrypt(stored, ENC_KEY) == FAKE_KEY


def test_update_with_key_never_returns_key():
    client, repo = _client("org_admin")
    resp = client.put(f"/connections/{CONN_ID}", json={"api_key": FAKE_KEY})
    assert resp.status_code == 200
    assert FAKE_KEY not in resp.text and "api_key_encrypted" not in resp.json()


def test_saving_key_without_encryption_key_is_refused():
    client, repo = _client("org_admin", FakeRepo(), encryption_key="")
    resp = client.post("/connections", json=CREATE_BODY)
    assert resp.status_code == 400
    assert "APEX_ENCRYPTION_KEY" in resp.json()["detail"]
    assert repo.created == {}


def test_env_connection_works_without_encryption_key():
    client, repo = _client("org_admin", FakeRepo(), encryption_key="")
    resp = client.post(
        "/connections",
        json={"name": "e", "connection_type": "vendor_api", "provider": "openai",
              "auth_type": "env", "api_key_env_var": "OPENAI_API_KEY"},
    )
    assert resp.status_code == 201


def test_delete_with_agents_conflicts_and_lists_them():
    repo = FakeRepo(existing=_conn(), agents=["Alpha", "Beta"])
    client, _ = _client("org_admin", repo)
    resp = client.delete(f"/connections/{CONN_ID}")
    assert resp.status_code == 409
    assert "Alpha" in resp.json()["detail"] and "Beta" in resp.json()["detail"]
    assert "Reassign" in resp.json()["detail"]
    assert not repo.deleted
    assert client.delete(f"/connections/{CONN_ID}?force=true").status_code == 409


def test_delete_without_agents_succeeds():
    repo = FakeRepo(existing=_conn())
    client, _ = _client("org_admin", repo)
    assert client.delete(f"/connections/{CONN_ID}").status_code == 204
    assert repo.deleted


def test_scoped_api_key_agents_scopes_keep_connections_view():
    from apex.core.security import _scopes_to_permissions

    assert "connections:view" in _scopes_to_permissions(["agents:read"])
    assert "connections:view" not in _scopes_to_permissions(["chat:send"])
