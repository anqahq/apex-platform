"""Unexpected errors never leak exception text; every error body carries a request id."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apex.api.error_handlers import register_error_handlers
from apex.api.main import global_exception_handler
from apex.api.middleware import request_id_middleware
from apex.core.error_safety import redact_secrets, safe_error_message
from apex.core.exceptions import NotFoundError
from apex.runtime.errors import ProviderError, RuntimeTimeout

SECRET = "sk-" + "abcdef1234567890" + "SECRET"


def _client() -> TestClient:
    app = FastAPI()
    app.middleware("http")(request_id_middleware)
    register_error_handlers(app)
    app.add_exception_handler(Exception, global_exception_handler)

    @app.get("/boom")
    async def boom():
        raise RuntimeError(f"upstream https://api.x.com/v1?key={SECRET} failed")

    @app.get("/nf")
    async def nf():
        raise NotFoundError("missing")

    return TestClient(app, raise_server_exceptions=False)


def test_unexpected_error_body_has_no_exception_text() -> None:
    resp = _client().get("/boom", headers={"X-Request-ID": "req-12345678"})
    assert resp.status_code == 500
    assert "upstream" not in resp.text and SECRET not in resp.text
    assert resp.json()["request_id"] == "req-12345678"
    assert resp.headers["X-Request-ID"] == "req-12345678"


def test_generated_request_id_when_header_unsafe() -> None:
    resp = _client().get("/nf", headers={"X-Request-ID": "bad id\t<script>"})
    assert resp.status_code == 404
    assert resp.json()["request_id"] == resp.headers["X-Request-ID"]
    assert len(resp.headers["X-Request-ID"]) == 36


@pytest.mark.parametrize(
    "exc,expect",
    [
        (ProviderError(f"bad key {SECRET}", status_code=429), "rate limiting"),
        (ProviderError("x", status_code=401), "authentication"),
        (ProviderError("x", status_code=503, retryable=True), "unavailable"),
        (RuntimeTimeout("deadline"), "timed out"),
        (RuntimeError(f"secret {SECRET}"), "Agent execution failed"),
    ],
)
def test_safe_error_message_is_generic(exc, expect) -> None:
    msg = safe_error_message(exc)
    assert expect in msg
    assert SECRET not in msg and "bad key" not in msg


def test_redact_secrets() -> None:
    text = f"Bearer abc.def-123 {SECRET} https://h/p?api_key=zzz&x=1"
    out = redact_secrets(text)
    assert "abc.def" not in out and SECRET not in out and "zzz" not in out
    assert "x=1" in out


def test_uuid_is_not_redacted_but_long_tokens_are() -> None:
    uid = "123e4567-e89b-12d3-a456-426614174000"
    assert redact_secrets(f"agent {uid} not found") == f"agent {uid} not found"
    assert "[REDACTED]" in redact_secrets("tok " + "A" * 40)


def test_dsn_credentials_are_masked() -> None:
    dsn = "postgresql+asyncpg://app:" + "pw" + "word@db:5432/x"
    out = redact_secrets(f"connect {dsn} failed")
    assert "pword" not in out and "postgresql+asyncpg://***@db:5432/x" in out


def test_log_exc_info_skips_provider_errors() -> None:
    from apex.core.error_safety import log_exc_info

    assert log_exc_info(ProviderError("x")) is False
    assert log_exc_info(RuntimeTimeout("x")) is False
    assert log_exc_info(ValueError("x")) is True
