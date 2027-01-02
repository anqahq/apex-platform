"""Enterprise SSO seam.

Community code defines the interface and relay-state helpers.
Enterprise registers a concrete SsoHandler at startup.
"""

import hmac as _hmac
import json
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Optional, Protocol, runtime_checkable
from urllib.parse import urlsplit

from apex.core.config import settings
from apex.core.security import hmac_sha256

_RELAY_TTL = 600  # 10 minutes


# ---------------------------------------------------------------------------
# Shared types (used by both community routes and enterprise implementation)
# ---------------------------------------------------------------------------

@dataclass
class SamlAssertion:
    name_id: str
    email: str
    attributes: dict
    assertion_id: Optional[str]
    not_on_or_after: Optional[float] = None  # epoch seconds; bounds how long the id is remembered


# ---------------------------------------------------------------------------
# RelayState helpers (CSRF protection) — live here so community routes can
# call sign/verify without importing the enterprise service.
# ---------------------------------------------------------------------------

def sign_relay_state(data: dict) -> str:
    payload = json.dumps({**data, "exp": int(time.time()) + _RELAY_TTL}, separators=(",", ":"))
    sig = hmac_sha256(payload, settings.secret_key)
    return f"{payload}.{sig}"


def verify_relay_state(relay: str) -> dict:
    try:
        payload_str, sig = relay.rsplit(".", 1)
        expected = hmac_sha256(payload_str, settings.secret_key)
        if not _hmac.compare_digest(sig.encode(), expected.encode()):
            raise ValueError("signature mismatch")
        data = json.loads(payload_str)
        if data.get("exp", 0) < int(time.time()):
            raise ValueError("expired")
        return data
    except (ValueError, KeyError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid relay state: {exc}") from exc


# ---------------------------------------------------------------------------
# Handler protocol — enterprise implements, community calls
# ---------------------------------------------------------------------------

@runtime_checkable
class SsoHandler(Protocol):
    async def get_login_url(self, cfg, relay_state: str, request_meta: dict) -> str: ...
    async def parse_assertion(self, cfg, post_data: dict, request_meta: dict) -> SamlAssertion: ...
    async def get_sp_metadata(self, cfg, request_meta: dict) -> str: ...
    def extract_name(self, assertion: SamlAssertion, cfg) -> Optional[str]: ...
    def extract_role(self, assertion: SamlAssertion, cfg) -> str: ...


_DEFAULT_PORTS = {"http": 80, "https": 443}


def normalize_public_base_url(public_base_url: str) -> str:
    """scheme://host[:port][/path] with no trailing slash and no explicit default port, so the
    SP URLs and the request meta derived from it always agree (https://x:443 == https://x)."""
    base = urlsplit(public_base_url.strip())
    scheme = base.scheme or "http"
    port = base.port
    netloc = base.hostname or "localhost"
    if ":" in netloc:
        netloc = f"[{netloc}]"
    if port is not None and port != _DEFAULT_PORTS.get(scheme):
        netloc = f"{netloc}:{port}"
    return f"{scheme}://{netloc}{base.path.rstrip('/')}"


def saml_request_meta(public_base_url: str, path: str, query: Mapping[str, str]) -> dict:
    """SAML request description built from the configured public URL, never from the
    incoming Host/scheme: behind the portal proxy the API sees an internal host."""
    base = urlsplit(normalize_public_base_url(public_base_url))
    return {
        "https": "on" if base.scheme == "https" else "off",
        "http_host": base.hostname,
        "server_port": str(base.port or _DEFAULT_PORTS[base.scheme]),
        "script_name": f"{base.path}{path}",
        "get_data": dict(query),
        "post_data": {},
    }


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

_handler: Optional[SsoHandler] = None


def register_sso_handler(handler: SsoHandler) -> None:
    global _handler
    _handler = handler


def get_sso_handler() -> Optional[SsoHandler]:
    return _handler
