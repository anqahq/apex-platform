"""Unit tests for require_permission dependency."""

from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fastapi import Depends as FastAPIDepends

from apex.api.dependencies import require_permission


def _make_app(permission: str, principal: dict):
    app = FastAPI()

    async def _fake_principal():
        return principal

    @app.get("/test")
    async def test_route(p: dict = FastAPIDepends(require_permission(permission))):
        return {"ok": True}

    # Override the inner dependency
    from apex.api.dependencies import get_current_principal
    app.dependency_overrides[get_current_principal] = _fake_principal
    return app


# ── JWT caller ────────────────────────────────────────────────────────────────

def test_jwt_caller_with_exact_permission():
    principal = {"_auth": "jwt", "permissions": ["agents:view"], "org_id": str(uuid4())}
    client = TestClient(_make_app("agents:view", principal))
    assert client.get("/test").status_code == 200


def test_jwt_caller_with_wildcard_star():
    principal = {"_auth": "jwt", "permissions": ["*"], "org_id": str(uuid4())}
    client = TestClient(_make_app("agents:create", principal))
    assert client.get("/test").status_code == 200


def test_jwt_caller_with_resource_wildcard():
    principal = {"_auth": "jwt", "permissions": ["agents:create", "agents:edit", "agents:view", "agents:delete"], "org_id": str(uuid4())}
    client = TestClient(_make_app("agents:view", principal))
    assert client.get("/test").status_code == 200


def test_jwt_caller_missing_permission():
    principal = {"_auth": "jwt", "permissions": ["knowledge:view"], "org_id": str(uuid4())}
    client = TestClient(_make_app("agents:view", principal))
    assert client.get("/test").status_code == 403


# ── API key caller ────────────────────────────────────────────────────────────

def test_api_key_caller_with_mapped_permissions():
    # API key callers have permissions derived from scopes via _scopes_to_permissions
    principal = {
        "_auth": "api_key",
        "permissions": ["agents:create", "agents:edit", "agents:delete"],
        "_scopes": ["agents:write"],
        "org_id": str(uuid4()),
    }
    client = TestClient(_make_app("agents:create", principal))
    assert client.get("/test").status_code == 200


def test_api_key_caller_denied():
    principal = {
        "_auth": "api_key",
        "permissions": ["agents:view"],
        "_scopes": ["agents:read"],
        "org_id": str(uuid4()),
    }
    client = TestClient(_make_app("agents:create", principal))
    assert client.get("/test").status_code == 403
