"""Write routes beyond agent CRUD: built-in roles without the permission get 403, with it get past the guard
(agents:edit for agents/evaluation/schedules, tools:* for tools, connections:manage / org:manage for model refs / webhooks).

Only the guard is under test; with a fake session the handlers fail after it (500), never 403.
"""

from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apex.api.dependencies import get_current_principal, get_current_user_from_token
from apex.api.v1.routes import agents, api_keys, evaluation, model_refs, schedules, tools, webhooks
from apex.core.database import get_db
from apex.core.security import ROLE_PERMISSIONS, expand_permissions
from apex.repositories.role_repository import _BUILTIN_ROLES

AGENT, ITEM = uuid4(), uuid4()
# Roles are "builtin:<name>" (role_repository, what RoleAssignment rows give) or "legacy:<name>"
# (core.security.ROLE_PERMISSIONS, what members without a RoleAssignment get).
EDITORS = (
    ["builtin:admin", "builtin:agent_builder", "legacy:org_admin", "legacy:agent_builder", "legacy:content_manager"],
    ["builtin:end_user", "builtin:analyst", "legacy:end_user", "legacy:analyst"],
)
ADMIN_ONLY = (
    ["builtin:admin", "legacy:org_admin"],
    [
        "builtin:agent_builder", "builtin:analyst", "builtin:end_user",
        "legacy:agent_builder", "legacy:content_manager", "legacy:analyst", "legacy:end_user",
    ],
)

FAMILIES = {
    "agents set-default": (agents.router, *EDITORS, [("post", f"/agents/{AGENT}/set-default", None)]),
    "agents public tokens": (
        agents.router,
        *EDITORS,
        [
            ("post", f"/agents/{AGENT}/public-tokens", {"name": "t"}),
            ("delete", f"/agents/{AGENT}/public-tokens/{ITEM}", None),
        ],
    ),
    "judge configs": (
        evaluation.router,
        *EDITORS,
        [
            ("post", "/evaluation/judge-configs", {"name": "j", "model_ref_id": str(ITEM)}),
            ("patch", f"/evaluation/judge-configs/{ITEM}", {"name": "j"}),
            ("delete", f"/evaluation/judge-configs/{ITEM}", None),
        ],
    ),
    "saved conversations": (
        evaluation.router,
        *EDITORS,
        [
            ("post", "/evaluation/saved-conversations", {"conversation_id": str(ITEM)}),
            ("delete", f"/evaluation/saved-conversations/{ITEM}", None),
        ],
    ),
    "test suites": (
        evaluation.router,
        *EDITORS,
        [
            ("post", "/evaluation/test-suites", {"name": "s", "saved_conversation_ids": []}),
            ("patch", f"/evaluation/test-suites/{ITEM}", {"name": "s"}),
            ("delete", f"/evaluation/test-suites/{ITEM}", None),
        ],
    ),
    "human scores": (
        evaluation.router,
        *EDITORS,
        [("post", f"/evaluation/runs/{ITEM}/scores/{ITEM}/human", {"score": 3})],
    ),
    "schedules": (
        schedules.router,
        *EDITORS,
        [
            ("post", f"/{AGENT}/schedules", {"name": "n", "cron": "0 * * * *", "prompt": "p"}),
            ("patch", f"/{AGENT}/schedules/{ITEM}", {"name": "n"}),
            ("delete", f"/{AGENT}/schedules/{ITEM}", None),
        ],
    ),
    "tools": (
        tools.router,
        *EDITORS,
        [
            ("post", "/tools", {"name": "t"}),
            ("put", f"/tools/{ITEM}", {"name": "t"}),
            ("delete", f"/tools/{ITEM}", None),
        ],
    ),
    "model refs": (
        model_refs.router,
        *ADMIN_ONLY,
        [
            ("post", "/model-refs", {"name": "m"}),
            ("put", f"/model-refs/{ITEM}", {"name": "m"}),
            ("delete", f"/model-refs/{ITEM}", None),
        ],
    ),
    "api keys": (
        api_keys.router,
        *ADMIN_ONLY,
        [
            ("post", "/api-keys", {"name": "k"}),
            ("get", "/api-keys", None),
            ("delete", f"/api-keys/{ITEM}", None),
        ],
    ),
    "webhooks": (
        webhooks.router,
        *ADMIN_ONLY,
        [
            ("post", "/webhooks", {"url": "https://example.com", "events": []}),
            ("patch", f"/webhooks/{ITEM}", {"active": False}),
            ("delete", f"/webhooks/{ITEM}", None),
            ("post", f"/webhooks/{ITEM}/test", None),
        ],
    ),
}


def _permissions(role: str) -> list[str]:
    table, name = role.split(":")
    return expand_permissions((_BUILTIN_ROLES if table == "builtin" else ROLE_PERMISSIONS)[name])


def _status(router, role: str, method: str, path: str, body) -> int:
    app = FastAPI()
    app.include_router(router)
    principal = {
        "_auth": "jwt",
        "sub": str(uuid4()),
        "org_id": str(uuid4()),
        "permissions": _permissions(role),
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


def _cases(allowed: bool):
    return [
        pytest.param(router, role, m, p, b, id=f"{name}-{role}-{m}")
        for name, (router, with_roles, without_roles, routes) in FAMILIES.items()
        for role in (with_roles if allowed else without_roles)
        for m, p, b in routes
    ]


@pytest.mark.parametrize("router,role,method,path,body", _cases(False))
def test_role_without_the_permission_gets_403(router, role, method, path, body):
    assert _status(router, role, method, path, body) == 403


@pytest.mark.parametrize("router,role,method,path,body", _cases(True))
def test_role_with_the_permission_passes_the_guard(router, role, method, path, body):
    assert _status(router, role, method, path, body) not in (401, 403)
