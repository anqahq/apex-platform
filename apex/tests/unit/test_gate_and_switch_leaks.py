"""E7-T3: every gated route answers 404 when off; switched-off features leave no side effects."""

import asyncio
import re
import secrets
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from apex.core.config import settings
from apex.core.exceptions import ForbiddenError
from apex.services.webhook_service import WebhookService

A = "00000000-0000-0000-0000-000000000001"
B = "00000000-0000-0000-0000-000000000002"

GATED_ROUTES = [
    ("schedules", "GET", f"/api/v1/agents/{A}/schedules"),
    ("schedules", "POST", f"/api/v1/agents/{A}/schedules"),
    ("schedules", "GET", f"/api/v1/agents/{A}/schedules/{B}"),
    ("schedules", "PATCH", f"/api/v1/agents/{A}/schedules/{B}"),
    ("schedules", "DELETE", f"/api/v1/agents/{A}/schedules/{B}"),
    ("webhooks", "GET", "/api/v1/webhooks"),
    ("webhooks", "POST", "/api/v1/webhooks"),
    ("webhooks", "GET", f"/api/v1/webhooks/{A}"),
    ("webhooks", "PATCH", f"/api/v1/webhooks/{A}"),
    ("webhooks", "DELETE", f"/api/v1/webhooks/{A}"),
    ("webhooks", "GET", f"/api/v1/webhooks/{A}/deliveries"),
    ("webhooks", "POST", f"/api/v1/webhooks/{A}/test"),
    ("custom_roles", "GET", "/api/v1/roles"),
    ("custom_roles", "POST", "/api/v1/roles"),
    ("custom_roles", "PATCH", f"/api/v1/roles/{A}"),
    ("custom_roles", "DELETE", f"/api/v1/roles/{A}"),
    ("custom_roles", "POST", f"/api/v1/roles/members/{A}/roles"),
    ("custom_roles", "DELETE", f"/api/v1/roles/members/{A}/roles/{B}"),
    ("custom_roles", "GET", f"/api/v1/roles/members/{A}/roles"),
    ("sso", "GET", "/api/v1/auth/saml/acme/login"),
    ("sso", "POST", "/api/v1/auth/saml/acme/acs"),
    ("sso", "GET", "/api/v1/auth/saml/acme/metadata"),
    ("sso", "GET", "/api/v1/auth/sso"),
    ("sso", "PUT", "/api/v1/auth/sso"),
    ("agent_versioning", "GET", f"/api/v1/agents/{A}/versions"),
    ("agent_versioning", "GET", f"/api/v1/agents/{A}/versions/1"),
    ("agent_versioning", "POST", f"/api/v1/agents/{A}/versions/1/restore"),
    ("retention", "GET", "/api/v1/orgs/retention"),
    ("retention", "PUT", f"/api/v1/orgs/{A}/retention"),
]


@pytest.fixture(scope="module")
def client():
    from apex.api.main import app

    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize(("feature", "method", "path"), GATED_ROUTES)
def test_gated_route_404_when_off_and_reachable_when_on(monkeypatch, client, feature, method, path):
    monkeypatch.setattr(settings, "apex_features", "")
    off = client.request(method, path, json={})
    assert off.status_code == 404
    assert off.json() == {"detail": "Not Found"}

    monkeypatch.setattr(settings, "apex_features", feature)
    on = client.request(method, path, json={})
    assert not (on.status_code == 404 and on.json() == {"detail": "Not Found"})


def test_every_feature_dependency_route_is_in_the_list():
    from apex.api.main import app

    found = set()
    for included in app.routes:
        inner = getattr(included, "original_router", None)
        if inner is None:
            continue
        prefix = included.include_context.prefix
        router_deps = [d.dependency for d in inner.dependencies] + [
            d.dependency for d in included.include_context.dependencies
        ]
        for route in inner.routes:
            deps = router_deps + [d.dependency for d in getattr(route, "dependencies", [])]
            if any(getattr(d, "__qualname__", "").startswith("require_feature") for d in deps):
                found.update((m, prefix + route.path) for m in route.methods)
    listed = {(m, p) for _, m, p in GATED_ROUTES}
    normalised = {(m, re.sub(r"\{[^}]+\}", "{x}", p)) for m, p in found}
    listed = {(m, re.sub(r"/(1|acme|[0-9a-f-]{36})(?=/|$)", "/{x}", p)) for m, p in listed}
    assert normalised == listed


def test_meta_features_is_unauthenticated(monkeypatch, client):
    from apex.api.main import app
    from apex.api.providers import get_auth_service

    monkeypatch.setattr(settings, "apex_features", "webhooks")
    monkeypatch.setitem(
        app.dependency_overrides, get_auth_service, lambda: SimpleNamespace(signup_open=AsyncMock(return_value=False))
    )
    resp = client.get("/api/v1/meta/features")
    assert resp.status_code == 200
    assert resp.json() == {"features": ["webhooks"], "signup_open": False}


@pytest.mark.asyncio
async def test_run_worker_periodic_none_uses_settings_features():
    from apex.jobs import worker

    shutdown = asyncio.Event()
    shutdown.set()
    captured = {}
    with patch.object(worker, "validate_periodic", lambda table, handlers: captured.update(t=table)):
        await worker.run_worker(
            handlers={},
            session_factory=MagicMock(),
            settings=SimpleNamespace(features=frozenset({"webhooks"})),
            runtime_factory=MagicMock(),
            shutdown=shutdown,
        )
    types = {p.job_type for p in captured["t"]}
    assert "webhook_retry_sweep" in types
    assert not types & {"schedule_tick", "retention_purge"}


# ── webhooks off ─────────────────────────────────────────────────────────────

def test_build_chat_service_webhooks_disabled_under_default_features(monkeypatch):
    from apex.services.chat_wiring import build_chat_service

    monkeypatch.setattr(settings, "apex_features", "retention")
    chat = build_chat_service(
        MagicMock(), vector_store=MagicMock(), embedding_service=MagicMock(),
        runtime=MagicMock(), redis=MagicMock(),
    )
    assert chat.webhook_service.enabled is False
    assert chat.quota_service.webhook_service.enabled is False


def test_build_chat_service_webhooks_enabled_when_switch_on(monkeypatch):
    from apex.services.chat_wiring import build_chat_service

    monkeypatch.setattr(settings, "apex_features", "webhooks")
    chat = build_chat_service(
        MagicMock(), vector_store=MagicMock(), embedding_service=MagicMock(), runtime=MagicMock()
    )
    assert chat.webhook_service.enabled is True


@pytest.mark.asyncio
async def test_fire_event_noop_when_disabled():
    repo, deliveries, enqueue = AsyncMock(), AsyncMock(), AsyncMock()
    svc = WebhookService(repo, deliveries, enqueue=enqueue, enabled=False)
    await svc.fire_event(uuid4(), "conversation.ended", {})
    repo.list_enabled_for_event.assert_not_called()
    deliveries.create.assert_not_called()
    enqueue.assert_not_called()


@pytest.mark.asyncio
async def test_deliver_does_not_post_when_disabled():
    repo, deliveries = AsyncMock(), AsyncMock()
    svc = WebhookService(repo, deliveries, enabled=False)
    with patch("apex.services.webhook_service.httpx.AsyncClient") as client_cls:
        await svc.deliver(uuid4())
    client_cls.assert_not_called()
    deliveries.get.assert_not_called()
    deliveries.mark_delivered.assert_not_called()


# ── force_sso with SSO off ───────────────────────────────────────────────────

async def _forced_login(monkeypatch, features):
    from apex.core.security import get_password_hash
    from apex.services.auth_service import AuthService

    monkeypatch.setattr(settings, "apex_features", features)
    password = secrets.token_urlsafe(12)
    user = SimpleNamespace(id=uuid4(), is_active=True, password_hash=get_password_hash(password))
    org = SimpleNamespace(id=uuid4(), slug="acme")
    memberships = MagicMock()
    memberships.first_active = AsyncMock(return_value=(SimpleNamespace(role="org_admin"), org))
    users = MagicMock()
    users.get_by_email = AsyncMock(return_value=user)
    sso = MagicMock()
    sso.get_forced = AsyncMock(return_value=SimpleNamespace(force_sso=True))
    throttle = MagicMock(check=AsyncMock(), clear=AsyncMock(), record_failure=AsyncMock())
    service = AuthService(
        session=MagicMock(commit=AsyncMock()), users=users, memberships=memberships,
        sso_configs=sso, role_repo=MagicMock(), role_service=MagicMock(),
        refresh_tokens=MagicMock(), throttle=throttle,
        allow_signup=True,
    )
    with pytest.raises(ForbiddenError) as exc:
        await service.login("a@b.c", password)
    return str(exc.value)


@pytest.mark.asyncio
async def test_force_sso_message_points_to_login_route_when_sso_on(monkeypatch):
    assert "/api/v1/auth/saml/acme/login" in await _forced_login(monkeypatch, "sso")


@pytest.mark.asyncio
async def test_force_sso_still_blocks_when_sso_off_without_route(monkeypatch):
    msg = await _forced_login(monkeypatch, "")
    assert msg == (
        "Single sign-on is required for this organisation but is disabled on this server. "
        "Contact your administrator."
    )
    assert "/api/v1" not in msg


# ── custom roles off ─────────────────────────────────────────────────────────

def _role_service(custom_roles, roles):
    from apex.services.role_service import RoleService

    svc = RoleService(AsyncMock(), custom_roles=custom_roles)
    svc.repo = AsyncMock()
    svc.repo.assignments_for_user = AsyncMock(
        return_value=[SimpleNamespace(role_id=r.id) for r in roles]
    )
    by_id = {r.id: r for r in roles}
    svc.repo.get = AsyncMock(side_effect=lambda rid: by_id.get(rid))
    return svc


def _role(perms, system):
    return SimpleNamespace(id=uuid4(), permissions=perms, is_system=system)


@pytest.mark.asyncio
async def test_custom_role_grants_ignored_when_off_and_kept_when_on():
    builtin = _role(["agents:view"], True)
    custom = _role(["evaluation:delete"], False)
    off = await _role_service(False, [builtin, custom]).resolve_permissions(uuid4(), uuid4())
    on = await _role_service(True, [builtin, custom]).resolve_permissions(uuid4(), uuid4())
    assert "agents:view" in off and "evaluation:delete" not in off
    assert {"agents:view", "evaluation:delete"} <= set(on)


@pytest.mark.asyncio
async def test_custom_only_assignment_falls_back_to_membership_role_when_off():
    svc = _role_service(False, [_role(["evaluation:delete"], False)])
    member = SimpleNamespace(role="org_admin")
    svc.session.execute = AsyncMock(
        return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=member))
    )
    perms = await svc.resolve_permissions(uuid4(), uuid4())
    assert "org:manage" in perms and "evaluation:delete" not in perms


# ── schedules re-enabled ─────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_stale_schedule_runs_once_and_next_run_is_computed_from_now():
    from apex.services.schedule_service import ScheduleService

    repo = AsyncMock()
    schedule = SimpleNamespace(
        id=uuid4(), agent_id=uuid4(), organization_id=uuid4(), cron_expression="*/5 * * * *",
        trigger_payload={"message": "hi"},
        next_run_at=datetime.now(timezone.utc) - timedelta(days=9),
    )
    before = datetime.now(timezone.utc)
    run = await ScheduleService(repo).stamp(schedule)
    assert run.message == "hi"
    repo.update.assert_awaited_once()
    next_run = repo.update.await_args.kwargs["next_run_at"]
    assert before < next_run <= before + timedelta(minutes=5, seconds=1)
