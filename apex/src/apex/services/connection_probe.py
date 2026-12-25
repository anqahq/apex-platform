"""Cheap provider calls for connections: key/URL check and live model list.

Pure of global state: the HTTP client and the clock are injected. Error messages are
plain language and never contain the key or any provider response body.
"""

from __future__ import annotations

import time
from collections.abc import Callable, MutableMapping
from dataclasses import dataclass
from enum import Enum
from typing import Any
from urllib.parse import urlparse

import httpx

from apex.runtime.langchain_models import DEFAULT_AZURE_API_VERSION, DEFAULT_BASE_URLS

PROBE_TIMEOUT_SECONDS = 10.0
MODEL_CACHE_TTL_SECONDS = 600.0
ANTHROPIC_VERSION = "2023-06-01"

_PUBLIC_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "groq": "https://api.groq.com/openai/v1",
    "anthropic": "https://api.anthropic.com",
    **DEFAULT_BASE_URLS,
}


class ProbeStatus(str, Enum):
    OK = "ok"
    KEY_REJECTED = "key_rejected"
    ERROR = "error"


class ProbeError(Exception):
    """A probe failed; ``str(error)`` is safe to show to the user."""

    def __init__(self, message: str, status: ProbeStatus = ProbeStatus.ERROR) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class ProbeTarget:
    provider: str
    base_url: str | None = None
    api_key: str | None = None
    api_version: str | None = None


@dataclass(frozen=True)
class ModelInfo:
    id: str
    name: str | None = None


@dataclass(frozen=True)
class TestResult:
    __test__ = False  # not a pytest class

    ok: bool
    model_count: int | None = None
    error: str | None = None
    status: ProbeStatus = ProbeStatus.OK


def build_request(target: ProbeTarget) -> tuple[str, dict[str, str], dict[str, str]]:
    """(url, headers, query params) of the model-list call for ``target``."""
    provider = target.provider.lower()
    base = (target.base_url or _PUBLIC_BASE_URLS.get(provider) or "").strip().rstrip("/")
    if not base:
        raise ProbeError("A base URL is required for this provider.")
    key = target.api_key
    if provider == "anthropic":
        root = base.removesuffix("/v1")
        headers = {"anthropic-version": ANTHROPIC_VERSION}
        if key:
            headers["x-api-key"] = key
        return f"{root}/v1/models", headers, {}
    if provider == "azure_openai":
        headers = {"api-key": key} if key else {}
        return (
            f"{base}/openai/models",
            headers,
            {"api-version": target.api_version or DEFAULT_AZURE_API_VERSION},
        )
    return f"{base}/models", ({"Authorization": f"Bearer {key}"} if key else {}), {}


def parse_models(payload: Any) -> list[ModelInfo]:
    """Model ids from an OpenAI-style (``data``) or Anthropic-style list; tolerant of junk."""
    items = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise ProbeError("The provider answered, but not with a model list. Check the base URL.")
    out = []
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            name = item.get("display_name")
            out.append(ModelInfo(id=item["id"], name=name if isinstance(name, str) else None))
    return out


def _host(url: str) -> str:
    return urlparse(url).netloc or "the server"


def error_for_status(status_code: int) -> str:
    if status_code in (401, 403):
        return "The provider rejected the API key (invalid key or no permission)."
    if status_code == 404:
        return "The provider does not offer a model list at this URL. Check the base URL."
    if status_code == 429:
        return "The provider is rate limiting requests. Try again in a moment."
    return f"The provider returned an unexpected error (HTTP {status_code})."


async def fetch_models(target: ProbeTarget, client: httpx.AsyncClient) -> list[ModelInfo]:
    """Call the provider's model list. Raises ``ProbeError`` with a safe message."""
    url, headers, params = build_request(target)
    try:
        response = await client.get(
            url,
            headers=headers,
            params=params,
            timeout=PROBE_TIMEOUT_SECONDS,
            follow_redirects=False,
        )
    except httpx.TimeoutException:
        raise ProbeError(f"Cannot reach {_host(url)}: the request timed out.") from None
    except httpx.InvalidURL:
        raise ProbeError("The base URL is not valid.") from None
    except httpx.HTTPError:
        raise ProbeError(f"Cannot reach {_host(url)}. Check the base URL and network.") from None
    if response.status_code >= 400:
        raise ProbeError(
            error_for_status(response.status_code),
            ProbeStatus.KEY_REJECTED if response.status_code in (401, 403) else ProbeStatus.ERROR,
        )
    if response.status_code >= 300:
        raise ProbeError(error_for_status(response.status_code))
    try:
        payload = response.json()
    except ValueError:
        raise ProbeError(
            "The provider answered, but not with a model list. Check the base URL."
        ) from None
    return parse_models(payload)


async def check_target(target: ProbeTarget, client: httpx.AsyncClient) -> TestResult:
    try:
        models = await fetch_models(target, client)
    except ProbeError as e:
        return TestResult(ok=False, error=str(e), status=e.status)
    return TestResult(ok=True, model_count=len(models))


def model_cache_key(conn: Any) -> str:
    """Cache key covering everything that changes the answer; any such change misses."""
    parts = (
        conn.id, conn.organization_id, conn.provider, conn.base_url, conn.auth_type,
        conn.api_key_env_var, (conn.config or {}).get("api_version"), conn.key_updated_at,
    )
    return "|".join("" if p is None else str(p) for p in parts)


class ModelListCache:
    """In-memory TTL cache, per process (not shared between workers). State is owned by the instance."""

    def __init__(
        self,
        ttl: float = MODEL_CACHE_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        store: MutableMapping[str, tuple[float, list[ModelInfo]]] | None = None,
    ) -> None:
        self._ttl = ttl
        self._clock = clock
        self._store: MutableMapping[str, tuple[float, list[ModelInfo]]] = (
            {} if store is None else store
        )

    def get(self, key: str) -> list[ModelInfo] | None:
        hit = self._store.get(key)
        if hit is None or self._clock() - hit[0] >= self._ttl:
            return None
        return hit[1]

    def put(self, key: str, models: list[ModelInfo]) -> None:
        self._store[key] = (self._clock(), models)

    def invalidate(self, key: str) -> None:
        self._store.pop(key, None)
