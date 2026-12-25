"""Connection test + model list against a fake HTTP transport (no network)."""

import httpx
import pytest

from apex.core.exceptions import BadGatewayError
from apex.services.connection_probe import (
    ModelInfo, ModelListCache, ProbeTarget, build_request, check_target,
)

KEY = "sk-" + "x" * 20


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_request_shapes():
    url, headers, _ = build_request(ProbeTarget("openai", api_key=KEY))
    assert url == "https://api.openai.com/v1/models" and headers["Authorization"] == f"Bearer {KEY}"
    url, headers, _ = build_request(ProbeTarget("anthropic", api_key=KEY))
    assert url == "https://api.anthropic.com/v1/models" and headers["x-api-key"] == KEY
    url, headers, params = build_request(ProbeTarget("azure_openai", "https://r.openai.azure.com/", KEY))
    assert url == "https://r.openai.azure.com/openai/models" and "api-version" in params
    url, headers, _ = build_request(ProbeTarget("ollama"))
    assert url == "http://localhost:11434/v1/models" and not headers


@pytest.mark.asyncio
async def test_ok_counts_models():
    def handler(request):
        return httpx.Response(200, json={"data": [{"id": "a"}, {"id": "b"}]})

    async with _client(handler) as c:
        result = await check_target(ProbeTarget("openai", api_key=KEY), c)
    assert result.ok and result.model_count == 2 and result.error is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response,expected",
    [
        (httpx.Response(401, text=f"bad key {KEY}"), "rejected the API key"),
        (httpx.Response(404, text="nope"), "base URL"),
        (httpx.Response(500, text=f"boom {KEY}"), "HTTP 500"),
        (httpx.Response(200, text="<html>"), "not with a model list"),
        (httpx.ConnectError(f"refused {KEY}"), "Cannot reach"),
        (httpx.ReadTimeout("slow"), "timed out"),
    ],
)
async def test_error_mapping_never_leaks_key_or_body(response, expected):
    def handler(request):
        if isinstance(response, Exception):
            raise response
        return response

    async with _client(handler) as c:
        result = await check_target(ProbeTarget("openai", "https://example.test/v1", KEY), c)
    assert not result.ok and expected in (result.error or "")
    assert KEY not in (result.error or "")


class _Repo:
    def __init__(self):
        from types import SimpleNamespace
        self.conn = SimpleNamespace(
            id=__import__("uuid").uuid4(), provider="openai", connection_type="vendor_api",
            base_url=None, auth_type="none", api_key_env_var=None, config={}, name="c",
            key_status="unknown", organization_id=__import__("uuid").uuid4(), key_updated_at=None,
        )

    async def get_for_org(self, id, org):
        return self.conn


@pytest.mark.asyncio
async def test_model_list_is_cached_per_connection_and_expires():
    from apex.services.connection_service import ConnectionService

    calls = []
    now = [0.0]

    def handler(request):
        calls.append(request.url)
        return httpx.Response(200, json={"data": [{"id": "m1"}]})

    repo = _Repo()
    cache = ModelListCache(ttl=600, clock=lambda: now[0])
    svc = ConnectionService(repo, http_client_factory=lambda: _client(handler), model_cache=cache)
    org = __import__("uuid").uuid4()
    first = await svc.list_models(repo.conn.id, org)
    now[0] = 599
    await svc.list_models(repo.conn.id, org)
    assert first == [ModelInfo("m1")] and len(calls) == 1
    now[0] = 601
    await svc.list_models(repo.conn.id, org)
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_model_list_failure_is_bad_gateway():
    from apex.services.connection_service import ConnectionService

    repo = _Repo()
    svc = ConnectionService(
        repo, http_client_factory=lambda: _client(lambda r: httpx.Response(401, text="x"))
    )
    with pytest.raises(BadGatewayError, match="rejected the API key"):
        await svc.list_models(repo.conn.id, __import__("uuid").uuid4())
