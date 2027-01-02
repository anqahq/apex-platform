"""PUBLIC_BASE_URL is validated at load and normalised once for every SAML URL."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from apex.core.config import Settings
from apex.services.auth_service import saml_sp_urls
from apex.services.sso_registry import normalize_public_base_url, saml_request_meta

PATH = "/api/v1/auth/saml/acme/acs"


@pytest.mark.parametrize(
    ("explicit", "plain"),
    [
        ("https://apex.example.com:443", "https://apex.example.com"),
        ("http://apex.example.com:80/", "http://apex.example.com"),
        ("https://apex.example.com:8443/p/", "https://apex.example.com:8443/p"),
    ],
)
def test_default_port_is_normalised_once(explicit, plain):
    assert normalize_public_base_url(explicit) == plain
    with patch("apex.services.auth_service.settings", SimpleNamespace(public_base_url=explicit)):
        acs = saml_sp_urls("acme")[1]
    meta = saml_request_meta(explicit, PATH, {})
    scheme = "https" if meta["https"] == "on" else "http"
    port = "" if meta["server_port"] == ("443" if scheme == "https" else "80") else f":{meta['server_port']}"
    assert acs == f"{scheme}://{meta['http_host']}{port}{meta['script_name']}"
    assert acs == f"{plain}{PATH}"


@pytest.mark.parametrize("bad", ["apex.example.com", "//apex.example.com", "https://", "ftp://x.example.com", ""])
def test_public_base_url_without_scheme_or_host_is_rejected(bad):
    with pytest.raises(ValidationError, match="PUBLIC_BASE_URL"):
        Settings(public_base_url=bad)


def test_public_base_url_valid_is_kept():
    assert Settings(public_base_url="https://apex.example.com/").public_base_url == "https://apex.example.com/"


def test_public_base_url_with_non_numeric_port_is_rejected():
    with pytest.raises(ValidationError, match="PUBLIC_BASE_URL"):
        Settings(public_base_url="https://apex.example.com:abc")
