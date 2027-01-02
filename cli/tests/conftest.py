import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from apex_cli import cli
from apex_cli.client import ApexClient

Handler = Callable[[httpx.Request], Any]


class FakeApi:
    """Routes (method, path under /api/v1) to canned bodies and records every request."""

    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], Any] = {}
        self.calls: list[tuple[str, str, Any]] = []

    def on(self, method: str, path: str, body: Any) -> None:
        self.routes[(method, path)] = body

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1")
        is_json = request.headers.get("content-type", "").startswith("application/json")
        payload = json.loads(request.content) if request.content and is_json else None
        self.calls.append((request.method, path, payload))
        body = self.routes.get((request.method, path))
        if body is None:
            return httpx.Response(404, json={"detail": f"no route {request.method} {path}"})
        if callable(body):
            body = body(payload)
        if isinstance(body, httpx.Response):
            return body
        return httpx.Response(200, json=body)

    def posted(self, path: str) -> list[Any]:
        return [p for m, u, p in self.calls if m == "POST" and u == path]


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> FakeApi:
    fake = FakeApi()
    monkeypatch.setattr(
        cli, "make_client", lambda: ApexClient("https://apex.test", "apex_key", httpx.MockTransport(fake))
    )
    return fake


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()
