"""HTTP access to the Apex API: one small client, errors as `ApexError` that never carry the key."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

import httpx

MAX_BODY_CHARS = 500
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_KEY_RE = re.compile(r"[\x21-\x7e]+")


class ApexError(Exception):
    """Anything the user can fix: bad configuration, a rejected request, a timeout."""


def clean_api_key(raw: str) -> str:
    key = raw.strip()
    if not _KEY_RE.fullmatch(key):
        raise ApexError("APEX_API_KEY must be printable ASCII without spaces or line breaks")
    return key


def check_url(url: str) -> str:
    try:
        parts = urlsplit(url.strip())
        host = parts.hostname
        _ = parts.port  # raises ValueError on a bad port
    except ValueError:
        raise ApexError("APEX_URL is not a valid URL") from None
    if parts.scheme not in ("http", "https") or not host:
        raise ApexError("APEX_URL must be an http(s) URL such as https://apex.example.com")
    if parts.scheme == "http" and host not in LOCAL_HOSTS:
        raise ApexError("APEX_URL must use https (http is only allowed for localhost)")
    return url.strip().rstrip("/")


def _truncate(text: str) -> str:
    return text if len(text) <= MAX_BODY_CHARS else text[:MAX_BODY_CHARS] + "…"


class ApexClient:
    def __init__(self, base_url: str, api_key: str, transport: httpx.BaseTransport | None = None):
        self._key = clean_api_key(api_key)
        self._http = httpx.Client(
            base_url=f"{check_url(base_url)}/api/v1",
            headers={"Authorization": f"Bearer {self._key}"},
            timeout=60.0,
            follow_redirects=False,
            transport=transport,
        )

    def _redact(self, text: str) -> str:
        return text.replace(self._key, "***")

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        where = f"{method} {path}"
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise ApexError(f"{where}: timed out") from exc
        except httpx.HTTPError as exc:
            # the exception text can hold request headers; name the error type only
            raise ApexError(f"{where}: request failed ({type(exc).__name__})") from exc
        if not response.is_success:
            raise ApexError(f"{where}: {response.status_code} {_truncate(self._redact(_detail(response)))}")
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise ApexError(f"{where}: the response is not JSON (is APEX_URL the Apex API?)") from exc

    def get(self, path: str, **params: Any) -> Any:
        return self.request("GET", path, params=params)

    def post(self, path: str, body: Any = None) -> Any:
        return self.request("POST", path, json=body)

    def upload(self, path: str, filename: str, data: bytes, content_type: str) -> Any:
        return self.request("POST", path, files={"file": (filename, data, content_type)})


def _detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
        detail = payload.get("detail", response.text) if isinstance(payload, dict) else response.text
    except ValueError:
        detail = response.text
    return detail if isinstance(detail, str) else str(detail)


def client_from_env(
    environ: Mapping[str, str] | None = None, transport: httpx.BaseTransport | None = None
) -> ApexClient:
    env = os.environ if environ is None else environ
    missing = [name for name in ("APEX_URL", "APEX_API_KEY") if not env.get(name, "").strip()]
    if missing:
        raise ApexError(f"set {' and '.join(missing)}")
    return ApexClient(env["APEX_URL"], env["APEX_API_KEY"], transport)
