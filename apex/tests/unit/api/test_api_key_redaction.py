"""``api_key`` must not reach logs, the 422 body or OTel attributes."""

import json
import logging

import pytest
from httpx import ASGITransport, AsyncClient

from apex.core.error_safety import redact_secrets
from apex.core.telemetry import scrub_attributes

KEY = "sk-" + "x" * 20


def test_redact_secrets_masks_json_api_key():
    text = json.dumps({"name": "c", "api_key": "plain-" + "k" * 6})
    out = redact_secrets(text)
    assert "plain-" not in out and '"name": "c"' in out


def test_otel_attributes_drop_api_key():
    assert scrub_attributes({"http.method": "POST", "api_key": KEY, "x.api-key": KEY}) == {
        "http.method": "POST"
    }


@pytest.mark.asyncio
async def test_422_never_logs_or_echoes_api_key(caplog, capsys):
    from apex.api.main import app

    caplog.set_level(logging.DEBUG)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        resp = await c.post(
            "/api/v1/connections/test", json={"provider": 5, "api_key": KEY}
        )
    assert resp.status_code in (401, 422)
    assert KEY not in resp.text
    assert KEY not in caplog.text
    captured = capsys.readouterr()
    assert KEY not in captured.out + captured.err
