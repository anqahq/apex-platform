"""The 422 handler must serialise validators that raise ValueError (ctx holds the exception)."""

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel, field_validator


class _Body(BaseModel):
    events: list[str]

    @field_validator("events")
    @classmethod
    def _check(cls, v: list[str]) -> list[str]:
        raise ValueError("bad event")


@pytest.mark.asyncio
async def test_validator_value_error_returns_422():
    from apex.api.main import app

    @app.post("/__test_validation_handler")
    async def _route(body: _Body) -> dict:
        return {}

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            resp = await c.post("/__test_validation_handler", json={"events": ["x"]})
    finally:
        app.router.routes = [
            r for r in app.router.routes if getattr(r, "path", "") != "/__test_validation_handler"
        ]
    assert resp.status_code == 422
    assert "bad event" in resp.text
