"""Connection service policy: env-key exfiltration, SSRF, cache key, key-follows-host."""

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from apex.core.exceptions import ValidationError
from apex.runtime.providers import ENV_VAR_UNAVAILABLE
from apex.services.connection_probe import (
    ModelListCache, ProbeStatus, ProbeTarget, check_target, model_cache_key,
)
from apex.services.connection_service import ConnectionService

KEY = "sk-" + "x" * 20
PUBLIC = lambda host: ["93.184.216.34"]  # noqa: E731


def _svc(repo=None, handler=None, allow=frozenset({"OPENAI_API_KEY"}), private=False, resolver=PUBLIC):
    seen = []

    def default(request):
        seen.append(request)
        return httpx.Response(200, json={"data": []})

    h = handler or default
    svc = ConnectionService(
        repo,
        http_client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(h)),
        shared_key_env_vars=lambda: allow,
        allow_private_urls=lambda: private,
        resolver=resolver,
    )
    return svc, seen


def _test_kwargs(**over):
    base = dict(
        provider="openai", connection_type="vendor_api", base_url=None, api_key=None,
        api_key_env_var=None, api_version=None,
    )
    return {**base, **over}


@pytest.mark.asyncio
async def test_unsaved_secret_key_to_attacker_url_is_refused(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "server-signing-secret")
    svc, seen = _svc(allow=frozenset({"SECRET_KEY"}))
    with pytest.raises(ValidationError, match=ENV_VAR_UNAVAILABLE):
        await svc.test_unsaved(
            **_test_kwargs(base_url="https://attacker.example/v1", api_key_env_var="SECRET_KEY")
        )
    assert seen == []


@pytest.mark.asyncio
async def test_unsaved_default_key_to_custom_url_is_refused(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "platform-key")
    svc, seen = _svc()
    with pytest.raises(ValidationError, match="default URL"):
        await svc.test_unsaved(**_test_kwargs(base_url="https://attacker.example/v1"))
    assert seen == []


@pytest.mark.asyncio
async def test_unsaved_ssrf_metadata_url_blocked():
    svc, seen = _svc()
    with pytest.raises(ValidationError, match="blocked address"):
        await svc.test_unsaved(**_test_kwargs(base_url="http://169.254.169.254/v1", api_key=KEY))
    assert seen == []


@pytest.mark.asyncio
async def test_unsaved_loopback_needs_flag_and_self_hosted_provider():
    kw = _test_kwargs(provider="ollama", connection_type="ollama", base_url="http://127.0.0.1:11434/v1")
    svc, _ = _svc(private=False)
    with pytest.raises(ValidationError, match="blocked address"):
        await svc.test_unsaved(**kw)
    svc, seen = _svc(private=True)
    assert (await svc.test_unsaved(**kw)).ok and len(seen) == 1
    svc, _ = _svc(private=True)
    with pytest.raises(ValidationError, match="blocked address"):
        await svc.test_unsaved(**_test_kwargs(base_url="http://127.0.0.1:1/v1", api_key=KEY))


@pytest.mark.asyncio
async def test_stored_key_to_public_custom_url_is_allowed():
    svc, seen = _svc()
    result = await svc.test_unsaved(**_test_kwargs(base_url="https://proxy.example/v1", api_key=KEY))
    assert result.ok and seen[0].headers["Authorization"] == f"Bearer {KEY}"


@pytest.mark.asyncio
async def test_probe_does_not_follow_redirects():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if len(calls) == 1:
            return httpx.Response(302, headers={"location": "http://169.254.169.254/"})
        return httpx.Response(200, json={"data": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        result = await check_target(ProbeTarget("openai", "https://example.test/v1", KEY), c)
    assert not result.ok and len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status_code,expected",
    [(200, ProbeStatus.OK), (401, ProbeStatus.KEY_REJECTED), (403, ProbeStatus.KEY_REJECTED),
     (500, ProbeStatus.ERROR), (404, ProbeStatus.ERROR)],
)
async def test_probe_status_enum(status_code, expected):
    handler = lambda r: httpx.Response(status_code, json={"data": []})  # noqa: E731
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        result = await check_target(ProbeTarget("openai", "https://example.test/v1", KEY), c)
    assert result.status is expected


def _conn(**over):
    base = dict(
        id=uuid4(), organization_id=uuid4(), provider="openai", base_url=None, auth_type="env",
        api_key_env_var="OPENAI_API_KEY", config={}, key_updated_at=None,
        connection_type="vendor_api", name="c", api_key_encrypted=None,
    )
    return SimpleNamespace(**{**base, **over})


@pytest.mark.parametrize(
    "change",
    [
        {"organization_id": uuid4()}, {"provider": "groq"}, {"base_url": "https://x.example"},
        {"auth_type": "stored"}, {"api_key_env_var": "OTHER"}, {"config": {"api_version": "v2"}},
        {"key_updated_at": datetime(2026, 1, 1, tzinfo=timezone.utc)},
    ],
)
def test_cache_key_changes_with_relevant_fields(change):
    conn = _conn()
    assert model_cache_key(conn) != model_cache_key(SimpleNamespace(**{**vars(conn), **change}))


@pytest.mark.asyncio
async def test_model_list_cache_misses_after_base_url_change():
    conn = _conn(auth_type="none")

    class Repo:
        async def get_for_org(self, id, org):
            return conn

    svc, seen = _svc(Repo())
    svc._model_cache = ModelListCache()
    await svc.list_models(conn.id, conn.organization_id)
    await svc.list_models(conn.id, conn.organization_id)
    assert len(seen) == 1
    conn.base_url = "https://other.example/v1"
    await svc.list_models(conn.id, conn.organization_id)
    assert len(seen) == 2


class _UpdateRepo:
    def __init__(self, existing):
        self.existing = existing
        self.updated = None

    async def get_for_org(self, id, org):
        return self.existing

    async def update(self, id, **kw):
        self.updated = kw
        return SimpleNamespace(**{**vars(self.existing), **kw})


def _stored():
    return _conn(auth_type="stored", api_key_env_var=None, api_key_encrypted="CT")


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [{"base_url": "https://other.example/v1"}, {"provider": "anthropic"}])
async def test_stored_key_does_not_follow_new_host(change):
    repo = _UpdateRepo(_stored())
    svc, _ = _svc(repo)
    with pytest.raises(ValidationError, match="new api_key"):
        await svc.update_connection(repo.existing.id, repo.existing.organization_id, **change)
    assert repo.updated is None


@pytest.mark.asyncio
async def test_stored_key_rename_and_same_url_allowed():
    repo = _UpdateRepo(_stored())
    svc, _ = _svc(repo)
    await svc.update_connection(repo.existing.id, repo.existing.organization_id, name="n")
    assert repo.updated == {"name": "n"}


@pytest.mark.asyncio
async def test_create_env_connection_validates_allowlist():
    svc, _ = _svc(_UpdateRepo(_conn()))
    for name in ("SECRET_KEY", "NOT_LISTED"):
        with pytest.raises(ValidationError, match=ENV_VAR_UNAVAILABLE):
            await svc.create_connection(
                organization_id=uuid4(), name="n", connection_type="vendor_api",
                provider="openai", auth_type="env", api_key_env_var=name,
            )
