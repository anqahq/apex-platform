"""Write routes outside agent CRUD need agents:edit: built-in roles without it get 403, with it get past the guard.

Only the guard is under test; with a fake session the handlers fail after it (500), never 403.
"""

from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apex.api.dependencies import get_current_principal, get_current_user_from_token
from apex.api.v1.routes import agents, evaluation, schedules
from apex.core.database import get_db
from apex.core.security import expand_permissions
from apex.repositories.role_repository import _BUILTIN_ROLES

AGENT, ITEM = uuid4(), uuid4()
EDIT = "agents:edit"

FAMILIES = {
    "agents set-default": (agents.router, EDIT, [("post", f"/agents/{AGENT}/set-default", None)]),
    "agents public tokens": (
        agents.router,
        EDIT,
        [
            ("post", f"/agents/{AGENT}/public-tokens", {"name": "t"}),
            ("delete", f"/agents/{AGENT}/public-tokens/{ITEM}", None),
        ],
    ),
    "judge configs": (
        evaluation.router,
        EDIT,
        [
            ("post", "/evaluation/judge-configs", {"name": "j", "model_ref_id": str(ITEM)}),
            ("patch", f"/evaluation/judge-configs/{ITEM}", {"name": "j"}),
            ("delete", f"/evaluation/judge-configs/{ITEM}", None),
        ],
    ),
    "saved conversations": (
        evaluation.router,
        EDIT,
        [
            ("post", "/evaluation/saved-conversations", {"conversation_id": str(ITEM)}),
            ("delete", f"/evaluation/saved-conversations/{ITEM}", None),
        ],
    ),
    "test suites": (
        evaluation.router,
        EDIT,
        [
            ("post", "/evaluation/test-suites", {"name": "s", "saved_conversation_ids": []}),
            ("patch", f"/evaluation/test-suites/{ITEM}", {"name": "s"}),
            ("delete", f"/evaluation/test-suites/{ITEM}", None),
        ],
    ),
    "human scores": (
        evaluation.router,
        EDIT,
        [("post", f"/evaluation/runs/{ITEM}/scores/{ITEM}/human", {"score": 3})],
    ),
    "schedules": (
        schedules.router,
        EDIT,
        [
            ("post", f"/{AGENT}/schedules", {"name": "n", "cron": "0 * * * *", "prompt": "p"}),
            ("patch", f"/{AGENT}/schedules/{ITEM}", {"name": "n"}),
            ("delete", f"/{AGENT}/schedules/{ITEM}", None),
        ],
    ),
}

WITHOUT = ["end_user", "analyst"]
WITH = ["admin", "agent_builder"]


def _status(router, role: str, method: str, path: str, body) -> int:
    app = FastAPI()
    app.include_router(router)
    principal = {
        "_auth": "jwt",
        "sub": str(uuid4()),
        "org_id": str(uuid4()),
        "permissions": expand_permissions(_BUILTIN_ROLES[role]),
    }

    async def _principal():
        return principal

    async def _db():
        yield MagicMock()

    app.dependency_overrides[get_current_principal] = _principal
    app.dependency_overrides[get_current_user_from_token] = _principal
    app.dependency_overrides[get_db] = _db
    client = TestClient(app, raise_server_exceptions=False)
    return client.request(method.upper(), path, json=body).status_code


def _cases(roles: list[str]):
    return [
        pytest.param(router, role, m, p, b, id=f"{name}-{role}-{m}")
        for name, (router, _permission, routes) in FAMILIES.items()
        for role in roles
        for m, p, b in routes
    ]


@pytest.mark.parametrize("router,role,method,path,body", _cases(WITHOUT))
def test_role_without_the_permission_gets_403(router, role, method, path, body):
    assert _status(router, role, method, path, body) == 403


@pytest.mark.parametrize("router,role,method,path,body", _cases(WITH))
def test_role_with_the_permission_passes_the_guard(router, role, method, path, body):
    assert _status(router, role, method, path, body) not in (401, 403)
