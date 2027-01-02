"""SAML request meta comes from PUBLIC_BASE_URL, not from the (internal) request host."""

from types import SimpleNamespace
from unittest.mock import patch

from starlette.datastructures import QueryParams, URL

from apex.api.v1.routes.auth import _saml_request_meta
from apex.services.auth_service import saml_sp_urls
from apex.services.sso_registry import saml_request_meta

PATH = "/api/v1/auth/saml/acme/acs"


def _destination(meta: dict) -> str:
    scheme = "https" if meta["https"] == "on" else "http"
    default = "443" if scheme == "https" else "80"
    port = "" if meta["server_port"] == default else f":{meta['server_port']}"
    return f"{scheme}://{meta['http_host']}{port}{meta['script_name']}"


def test_https_public_url():
    meta = saml_request_meta("https://apex.example.com/", PATH, {"a": "1"})
    assert meta["https"] == "on"
    assert meta["http_host"] == "apex.example.com"
    assert meta["server_port"] == "443"
    assert meta["get_data"] == {"a": "1"}
    assert _destination(meta) == saml_sp_urls_for("https://apex.example.com", "acme")[1]


def test_custom_port_and_path_prefix():
    meta = saml_request_meta("http://host:3000/prefix", PATH, {})
    assert (meta["https"], meta["http_host"], meta["server_port"]) == ("off", "host", "3000")
    assert meta["script_name"] == "/prefix" + PATH


def saml_sp_urls_for(base: str, slug: str) -> tuple[str, str]:
    with patch("apex.services.auth_service.settings", SimpleNamespace(public_base_url=base)):
        return saml_sp_urls(slug)


def test_route_ignores_internal_request_host():
    request = SimpleNamespace(
        url=URL(f"http://apex:8000{PATH}"), query_params=QueryParams("x=1")
    )
    with patch(
        "apex.api.v1.routes.auth.settings",
        SimpleNamespace(public_base_url="https://portal.example.com"),
    ):
        meta = _saml_request_meta(request)
    assert meta["http_host"] == "portal.example.com"
    assert meta["https"] == "on"
    assert meta["get_data"] == {"x": "1"}
    assert _destination(meta) == saml_sp_urls_for("https://portal.example.com", "acme")[1]
