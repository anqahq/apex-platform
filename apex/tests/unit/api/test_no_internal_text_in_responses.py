"""Routes and services must not put exception text of unexpected errors into responses."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException, Request

from apex.api.v1.routes import webhooks
from apex.core.exceptions import ValidationError
from apex.services.schedule_service import _validate_cron
from apex.services.tool_service import validate_api_tool_config

INTERNAL = "http://internal-host.local:9999/hook"


async def test_webhook_test_failure_hides_target_url() -> None:
    org = uuid4()
    svc = MagicMock()
    svc.webhook_repo.get = AsyncMock(
        return_value=SimpleNamespace(organization_id=org, url=INTERNAL, secret_encrypted=None, id=uuid4())
    )
    request = MagicMock(spec=Request)
    request.state = SimpleNamespace(request_id="rid-123")
    err = httpx.ConnectError(f"All connection attempts failed for {INTERNAL}")
    with patch.object(webhooks.httpx, "AsyncClient") as client, patch.object(
        webhooks, "decrypt_secret", return_value="s"
    ):
        client.return_value.__aenter__.return_value.post = AsyncMock(side_effect=err)
        with pytest.raises(HTTPException) as exc:
            await webhooks.test_webhook(request, uuid4(), {"org_id": str(org)}, svc)
    assert exc.value.status_code == 502
    assert "internal-host" not in str(exc.value.detail)


def test_service_validation_messages_are_domain_errors() -> None:
    with pytest.raises(ValidationError, match="http or https"):
        validate_api_tool_config({"url": "ftp://x", "method": "GET"})
    with pytest.raises(ValidationError, match="Invalid cron"):
        _validate_cron("not a cron")
