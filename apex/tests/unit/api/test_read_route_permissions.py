"""Sensitive read routes: roles without the permission get 403, roles with it get past the guard.

Evaluation reads need evaluation:view|evaluation:read|agents:edit (EvaluationReader); webhook, retention and
public-token reads need org:manage / agents:edit like their writes. Quota usage stays open to every member.
Only the guard is under test; with a fake session the handlers fail after it (500/503), never 403.
"""

from uuid import uuid4

import pytest

from apex.api.v1.routes import agents, evaluation, orgs, webhooks
from apex.core.security import expand_permissions, has_permission
from tests.unit.api.test_write_route_permissions import ADMIN_ONLY, EDITORS, _status

ID = uuid4()
ALL_ROLES = EDITORS[0] + EDITORS[1]
EVALUATION_READERS = (
    [
        "builtin:admin", "builtin:agent_builder", "builtin:analyst",
        "legacy:org_admin", "legacy:agent_builder", "legacy:content_manager", "legacy:analyst",
    ],
    ["builtin:end_user", "legacy:end_user"],
)
EVALUATION_GETS = [
    "/evaluation/judge-configs",
    f"/evaluation/judge-configs/{ID}",
    "/evaluation/saved-conversations",
    f"/evaluation/saved-conversations/{ID}",
    "/evaluation/runs",
    f"/evaluation/runs/{ID}",
    f"/evaluation/runs/{ID}/scores",
    "/evaluation/trends",
    "/evaluation/test-suites",
    f"/evaluation/test-suites/{ID}",
    f"/evaluation/test-suites/{ID}/runs",
    f"/evaluation/test-suites/{ID}/compare?new_run_id={ID}&baseline_run_id={ID}",
    f"/evaluation/checks/{ID}",
    "/evaluation/weak-spots",
]

FAMILIES = {
    "evaluation": (evaluation.router, *EVALUATION_READERS, [("get", p, None) for p in EVALUATION_GETS]),
    "webhooks": (
        webhooks.router,
        *ADMIN_ONLY,
        [("get", "/webhooks", None), ("get", f"/webhooks/{ID}", None), ("get", f"/webhooks/{ID}/deliveries", None)],
    ),
    "retention": (orgs.router, *ADMIN_ONLY, [("get", "/orgs/retention", None)]),
    "public tokens": (agents.router, *EDITORS, [("get", f"/agents/{ID}/public-tokens", None)]),
    "quota usage (open to members)": (orgs.router, ALL_ROLES, [], [("get", "/orgs/quota", None)]),
}


def _cases(allowed: bool):
    return [
        pytest.param(router, role, m, p, b, id=f"{name}-{role}-{m}-{p.split('?')[0]}")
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


def test_has_permission_matches_only_exact_or_star():
    assert has_permission(["agents:edit"], "agents:edit")
    assert has_permission(["*"], "org:manage")
    assert has_permission(["agents:*"], "agents:edit")
    assert not has_permission(["agents:*"], "agents:manage")
    assert not has_permission(["agents:view"], "agents:edit")
    assert not has_permission([], "agents:view")
    assert has_permission([], "anything", is_super_admin=True)


def test_resource_wildcard_expands_to_the_four_crud_actions_only():
    assert sorted(expand_permissions(["agents:*"])) == [f"agents:{a}" for a in ("create", "delete", "edit", "view")]
