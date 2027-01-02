"""HTTP access to the Apex API: one small client, errors as `ApexError`."""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

import httpx


class ApexError(Exception):
    """Anything the user can fix: bad configuration, a rejected request, a timeout."""


class ApexClient:
    def __init__(self, base_url: str, api_key: str, transport: httpx.BaseTransport | None = None):
        self._http = httpx.Client(
            base_url=f"{base_url.rstrip('/')}/api/v1",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=60.0,
            transport=transport,
        )

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise ApexError(f"{method} {path}: {exc}") from exc
        if response.is_error:
            raise ApexError(f"{method} {path}: {response.status_code} {_detail(response)}")
        return response.json() if response.content else None

    def get(self, path: str, **params: Any) -> Any:
        return self.request("GET", path, params=params)

    def post(self, path: str, body: Any = None) -> Any:
        return self.request("POST", path, json=body)


def _detail(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail", response.text)
    except (ValueError, AttributeError):
        return response.text
    return detail if isinstance(detail, str) else str(detail)


def client_from_env(
    environ: Mapping[str, str] | None = None, transport: httpx.BaseTransport | None = None
) -> ApexClient:
    env = os.environ if environ is None else environ
    missing = [name for name in ("APEX_URL", "APEX_API_KEY") if not env.get(name)]
    if missing:
        raise ApexError(f"set {' and '.join(missing)}")
    return ApexClient(env["APEX_URL"], env["APEX_API_KEY"], transport)
