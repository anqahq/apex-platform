"""Permission checks on knowledge endpoints."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apex.api.dependencies import get_current_principal, get_current_user_from_token
from apex.api.providers import get_knowledge_service
from apex.api.v1.routes.knowledge import router

KB = uuid4()
TOOL = uuid4()


def _client(permissions: list[str]) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    principal = {"_auth": "jwt", "permissions": permissions, "org_id": str(uuid4())}

    async def _principal():
        return principal

    service = MagicMock()
    service.list_knowledge_bases = AsyncMock(return_value=[])
    app.dependency_overrides[get_current_principal] = _principal
    app.dependency_overrides[get_current_user_from_token] = _principal
    app.dependency_overrides[get_knowledge_service] = lambda: service
    return TestClient(app, raise_server_exceptions=False)


ALL_PERMISSIONS = ["knowledge:view", "knowledge:create", "knowledge:edit", "knowledge:delete"]
DOC = uuid4()

READ_ENDPOINTS = [
    ("get", "/knowledge/knowledge-bases"),
    ("get", f"/knowledge/knowledge-bases/{KB}"),
    ("get", f"/knowledge/knowledge-bases/{KB}/documents"),
    ("post", f"/knowledge/knowledge-bases/{KB}/search"),
    ("get", f"/knowledge/knowledge-bases/{KB}/tools"),
]

WRITE_ENDPOINTS = [
    ("post", "/knowledge/knowledge-bases", "knowledge:create"),
    ("put", f"/knowledge/knowledge-bases/{KB}", "knowledge:edit"),
    ("delete", f"/knowledge/knowledge-bases/{KB}", "knowledge:delete"),
    ("post", f"/knowledge/knowledge-bases/{KB}/documents", "knowledge:edit"),
    ("post", f"/knowledge/knowledge-bases/{KB}/documents/upload-files", "knowledge:edit"),
    ("delete", f"/knowledge/knowledge-bases/{KB}/documents/{DOC}", "knowledge:delete"),
    ("post", f"/knowledge/knowledge-bases/{KB}/documents/bulk-delete", "knowledge:delete"),
    ("put", f"/knowledge/knowledge-bases/{KB}/tools/{TOOL}", "knowledge:edit"),
    ("delete", f"/knowledge/knowledge-bases/{KB}/tools/{TOOL}", "knowledge:delete"),
]


def _status(permissions: list[str], method: str, path: str) -> int:
    client = _client(permissions)
    return client.request(method.upper(), path, json={}).status_code


@pytest.mark.parametrize("method,path", READ_ENDPOINTS)
def test_read_requires_view(method, path):
    without_view = [p for p in ALL_PERMISSIONS if p != "knowledge:view"]
    assert _status(without_view, method, path) == 403
    assert _status(["knowledge:view"], method, path) != 403


@pytest.mark.parametrize("method,path,needed", WRITE_ENDPOINTS)
def test_write_requires_exact_permission(method, path, needed):
    others = [p for p in ALL_PERMISSIONS if p != needed]
    assert _status(others, method, path) == 403
    assert _status([needed], method, path) != 403


def test_read_forbidden_for_unrelated_permission():
    assert _status(["agents:view"], "get", "/knowledge/knowledge-bases") == 403


# ── KB tool config (API tool headers) only with tools:view ────────────────────

def _kb_tools_client(permissions: list[str]) -> TestClient:
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from apex.api.providers import get_owned_knowledge_base

    now = datetime.now(timezone.utc)
    tool = SimpleNamespace(
        id=TOOL, name="api", description="d", tool_type="api", knowledge_base_id=KB,
        config={"headers": {"Authorization": "Bearer secret"}}, organization_id=uuid4(),
        created_at=now, updated_at=now,
    )
    client = _client(permissions)
    service = client.app.dependency_overrides[get_knowledge_service]()
    service.list_tools = AsyncMock(return_value=[tool])
    client.app.dependency_overrides[get_owned_knowledge_base] = lambda: SimpleNamespace(id=KB)
    return client


def test_kb_tools_config_is_left_out_without_tools_view():
    body = _kb_tools_client(["knowledge:view"]).get(f"/knowledge/knowledge-bases/{KB}/tools").json()
    assert body[0]["name"] == "api" and body[0]["config"] is None


def test_kb_tools_config_is_returned_with_tools_view():
    body = _kb_tools_client(["knowledge:view", "tools:view"]).get(f"/knowledge/knowledge-bases/{KB}/tools").json()
    assert body[0]["config"]["headers"]["Authorization"] == "Bearer secret"
