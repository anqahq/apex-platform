import pytest

from apex.guardrails.bootstrap import build_guardrail_registry
from apex.jobs.handlers import _replay_guardrails


def _names(registry) -> set[str]:
    return {p["name"] for p in registry.list_all()}


@pytest.mark.parametrize(
    "env, extra",
    [
        ({}, set()),
        ({"LAKERA_ENABLED": "true"}, {"lakera"}),
        ({"PERSPECTIVE_ENABLED": "1"}, {"perspective"}),
        ({"LAKERA_ENABLED": "yes", "PERSPECTIVE_ENABLED": "TRUE"}, {"lakera", "perspective"}),
        ({"LAKERA_ENABLED": "0"}, set()),
    ],
)
def test_registry_providers_follow_env(env, extra):
    base = _names(build_guardrail_registry({}))
    assert {"pattern", "noop"} <= base
    assert _names(build_guardrail_registry(env)) == base | extra


def test_replay_guardrails_use_the_shared_registration(monkeypatch):
    monkeypatch.setenv("LAKERA_ENABLED", "true")
    monkeypatch.setenv("PERSPECTIVE_ENABLED", "true")
    service = _replay_guardrails(session=None)  # type: ignore[arg-type]
    assert _names(service.registry) == _names(build_guardrail_registry())
    assert {"lakera", "perspective"} <= _names(service.registry)
