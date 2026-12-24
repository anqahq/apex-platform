"""Permission checks on knowledge endpoints."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apex.api.dependencies import get_current_principal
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
    app.dependency_overrides[get_knowledge_service] = lambda: service
    return TestClient(app)


def test_read_allowed_with_view_permission():
    assert _client(["knowledge:view"]).get("/knowledge/knowledge-bases").status_code == 200


def test_read_forbidden_without_view_permission():
    assert _client(["agents:view"]).get("/knowledge/knowledge-bases").status_code == 403


@pytest.mark.parametrize(
    "method,path",
    [
        ("post", "/knowledge/knowledge-bases"),
        ("put", f"/knowledge/knowledge-bases/{KB}"),
        ("delete", f"/knowledge/knowledge-bases/{KB}"),
        ("post", f"/knowledge/knowledge-bases/{KB}/documents"),
        ("post", f"/knowledge/knowledge-bases/{KB}/documents/upload-files"),
        ("post", f"/knowledge/knowledge-bases/{KB}/documents/bulk-delete"),
        ("put", f"/knowledge/knowledge-bases/{KB}/tools/{TOOL}"),
        ("delete", f"/knowledge/knowledge-bases/{KB}/tools/{TOOL}"),
    ],
)
def test_write_forbidden_for_view_only_member(method, path):
    resp = _client(["knowledge:view"]).request(method.upper(), path, json={})
    assert resp.status_code == 403
