import logging

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from apex.api.dependencies import require_feature
from types import SimpleNamespace
from unittest.mock import AsyncMock

from apex.api.providers import get_auth_service
from apex.api.v1.routes.meta import router as meta_router
from apex.core.config import Settings, settings
from apex.core.features import DEFAULT_FEATURES, KNOWN_FEATURES, parse_features
from apex.jobs.registry import validate_periodic
from apex.jobs.worker import PERIODIC_JOBS, periodic_jobs_for


def test_parse_default_is_retention_only():
    assert parse_features(DEFAULT_FEATURES) == {"retention"}


def test_parse_empty_is_all_off():
    assert parse_features("") == frozenset()
    assert parse_features(" , ") == frozenset()


def test_parse_trims_and_lowercases():
    assert parse_features(" Webhooks , SSO,custom_roles ") == {"webhooks", "sso", "custom_roles"}


def test_parse_unknown_is_warned_and_ignored(caplog):
    parse_features.cache_clear()
    with caplog.at_level(logging.WARNING):
        assert parse_features("webhooks,bogus") == {"webhooks"}
    assert "bogus" in caplog.text


def test_known_features():
    assert KNOWN_FEATURES == {
        "schedules", "webhooks", "sso", "custom_roles", "retention"
    }


def _app() -> FastAPI:
    app = FastAPI()

    @app.get("/gated", dependencies=[Depends(require_feature("webhooks"))])
    def gated():
        return {"ok": True}

    app.include_router(meta_router, prefix="/api/v1")
    app.dependency_overrides[get_auth_service] = lambda: SimpleNamespace(
        signup_open=AsyncMock(return_value=True)
    )
    return app


def test_require_feature_404_when_off(monkeypatch):
    monkeypatch.setattr(settings, "apex_features", "retention")
    client = TestClient(_app())
    unknown = client.get("/nope")
    resp = client.get("/gated")
    assert resp.status_code == 404
    assert resp.json() == unknown.json()


def test_require_feature_passes_when_on(monkeypatch):
    monkeypatch.setattr(settings, "apex_features", "webhooks")
    assert TestClient(_app()).get("/gated").status_code == 200


def test_meta_features_sorted_and_public(monkeypatch):
    monkeypatch.setattr(settings, "apex_features", "webhooks,retention,bogus")
    resp = TestClient(_app()).get("/api/v1/meta/features")
    assert resp.status_code == 200
    assert resp.json() == {"features": ["retention", "webhooks"], "signup_open": True}


@pytest.mark.parametrize(
    ("features", "expected_gated"),
    [
        (set(), set()),
        ({"retention"}, {"retention_purge"}),
        ({"webhooks"}, {"webhook_retry_sweep"}),
        ({"schedules"}, {"schedule_tick"}),
        ({"webhooks", "schedules", "retention"}, {"webhook_retry_sweep", "schedule_tick", "retention_purge"}),
    ],
)
def test_periodic_table_per_feature_set(features, expected_gated):
    gated = {"webhook_retry_sweep", "schedule_tick", "retention_purge"}
    types = {p.job_type for p in periodic_jobs_for(features)}
    assert types & gated == expected_gated
    assert types - gated == {p.job_type for p in PERIODIC_JOBS} - gated


def test_periodic_table_validates_for_every_subset():
    handlers = {p.job_type: (lambda *_: None) for p in PERIODIC_JOBS}
    for feats in (set(), {"retention"}, set(KNOWN_FEATURES)):
        validate_periodic(periodic_jobs_for(feats), handlers)


def test_settings_default_and_explicit_empty(monkeypatch):
    monkeypatch.delenv("APEX_FEATURES", raising=False)
    assert Settings(_env_file=None).features == {"retention"}
    monkeypatch.setenv("APEX_FEATURES", "")
    assert Settings(_env_file=None).features == frozenset()


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/v1/webhooks"),
        ("GET", "/api/v1/roles"),
        ("GET", "/api/v1/agents/00000000-0000-0000-0000-000000000001/schedules"),
        ("GET", "/api/v1/auth/sso"),
        ("GET", "/api/v1/auth/saml/acme/login"),
    ],
)
def test_default_features_gate_real_routes(monkeypatch, method, path):
    from apex.api.main import app

    monkeypatch.setattr(settings, "apex_features", DEFAULT_FEATURES)
    resp = TestClient(app).request(method, path)
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Not Found"


def test_agent_versioning_is_not_a_feature_and_routes_exist(monkeypatch):
    from apex.api.main import app

    assert "agent_versioning" not in KNOWN_FEATURES
    monkeypatch.setattr(settings, "apex_features", DEFAULT_FEATURES)
    agent = "00000000-0000-0000-0000-000000000001"
    for method, path in [
        ("GET", f"/api/v1/agents/{agent}/versions"),
        ("GET", f"/api/v1/agents/{agent}/draft"),
        ("POST", f"/api/v1/agents/{agent}/draft/ship"),
    ]:
        assert TestClient(app).request(method, path).status_code == 401
