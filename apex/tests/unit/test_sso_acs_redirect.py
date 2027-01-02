"""The ACS redirect lands on a page the portal serves (/sso-callback; (auth) adds no segment)."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from apex.api.v1.routes.auth import saml_acs
from apex.core.config import settings
from apex.services.sso_registry import sign_relay_state

PORTAL_PAGE = Path(__file__).resolve().parents[3] / "portal" / "src" / "app" / "(auth)" / "sso-callback"


@pytest.mark.asyncio
async def test_acs_redirects_to_the_portal_sso_callback_page():
    handler = MagicMock(parse_assertion=AsyncMock(return_value=SimpleNamespace()))
    service = MagicMock(
        sso_config_for_slug=AsyncMock(return_value=SimpleNamespace()),
        sso_login=AsyncMock(return_value=SimpleNamespace(access_token="a", refresh_token="r")),
    )
    request = SimpleNamespace(
        url=SimpleNamespace(path="/api/v1/auth/saml/acme/acs"),
        query_params={},
        form=AsyncMock(return_value={"RelayState": sign_relay_state({"slug": "acme"}), "SAMLResponse": "x"}),
    )

    with patch("apex.api.v1.routes.auth.get_sso_handler", return_value=handler), patch.object(
        settings, "portal_url", "https://portal.example.com/"
    ):
        response = await saml_acs("acme", request, service)

    assert response.headers["location"] == "https://portal.example.com/sso-callback#sso_access_token=a&sso_refresh_token=r"
    if PORTAL_PAGE.parents[3].is_dir():
        assert PORTAL_PAGE.is_dir()
