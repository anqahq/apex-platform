"""Unit tests for SAML RelayState sign/verify."""

import time
from unittest.mock import patch

import pytest

from apex.services.sso_registry import sign_relay_state, verify_relay_state


def test_roundtrip():
    data = {"slug": "my-org", "next": "/dashboard"}
    token = sign_relay_state(data)
    result = verify_relay_state(token)
    assert result["slug"] == "my-org"
    assert result["next"] == "/dashboard"


def test_tampered_signature_rejected():
    token = sign_relay_state({"slug": "my-org", "next": "/dashboard"})
    tampered = token[:-4] + "XXXX"
    with pytest.raises(ValueError, match="Invalid relay state"):
        verify_relay_state(tampered)


def test_expired_token_rejected():
    # Freeze time so expiry is in the past.
    past = int(time.time()) - 700
    with patch("apex.services.sso_registry.time") as mock_time:
        mock_time.time.return_value = past
        token = sign_relay_state({"slug": "my-org", "next": "/dashboard"})

    with pytest.raises(ValueError, match="Invalid relay state"):
        verify_relay_state(token)


def test_missing_fields_present_after_decode():
    token = sign_relay_state({"slug": "acme", "next": "/agents"})
    data = verify_relay_state(token)
    assert "exp" in data
    assert data["slug"] == "acme"


def test_empty_string_rejected():
    with pytest.raises(ValueError, match="Invalid relay state"):
        verify_relay_state("")


def test_different_secret_rejected():
    token = sign_relay_state({"slug": "my-org", "next": "/dashboard"})
    # Swap a char in the last 8 chars of the hex sig to simulate a different secret.
    parts = token.rsplit(".", 1)
    bad = parts[0] + "." + parts[1][:2] + "ZZ" + parts[1][4:]
    with pytest.raises(ValueError):
        verify_relay_state(bad)
