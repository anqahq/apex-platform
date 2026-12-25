"""The generic OTLP export carries no SQL parameters, exception messages, URL secrets or credentials."""

import asyncio
import logging
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import StaticPool

from apex.core import telemetry
from apex.core.telemetry import (
    build_tracer_provider,
    scrub_sql,
    scrub_url,
    setup_telemetry,
    setup_telemetry_safely,
    shutdown_provider,
    shutdown_telemetry,
)

PARAM = "param-" + "x" * 10
PASSWORD = "pw" + "x" * 12
TOKEN = "tok" + "y" * 10


def _config(endpoint: str | None = "http://collector:4318", ratio: float = 1.0) -> SimpleNamespace:
    return SimpleNamespace(
        otel_exporter_otlp_endpoint=endpoint,
        otel_service_name="apex-test",
        otel_sample_ratio=ratio,
        langfuse_host=None,
        langfuse_public_key=None,
        langfuse_secret_key=None,
    )


def _dump(exporter: InMemorySpanExporter) -> str:
    return repr(
        [
            (s.name, dict(s.attributes), s.status.description, [(e.name, dict(e.attributes)) for e in s.events])
            for s in exporter.get_finished_spans()
        ]
    )


def test_failing_dbapi_query_exports_no_parameters() -> None:
    exporter = InMemorySpanExporter()
    sync_engine = create_engine("sqlite://", poolclass=StaticPool)
    app = FastAPI()
    engine = SimpleNamespace(sync_engine=sync_engine)
    provider = setup_telemetry(app, engine, _config(), exporter)
    assert provider is not None
    try:
        with pytest.raises(DBAPIError) as err:
            with provider.get_tracer("t").start_as_current_span("query"):
                with sync_engine.connect() as conn:
                    conn.execute(text("select * from missing where v = :p"), {"p": PARAM})
        assert PARAM in str(err.value)
    finally:
        asyncio.run(shutdown_telemetry(app, engine))
    dump = _dump(exporter)
    assert PARAM not in dump
    assert "exception" in dump and "OperationalError" in dump
    assert "SELECT missing" in dump


def test_httpx_url_loses_userinfo_and_query() -> None:
    exporter = InMemorySpanExporter()
    provider = build_tracer_provider(_config(), exporter)
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    HTTPXClientInstrumentor().instrument_client(client, tracer_provider=provider)
    client.get(f"https://user:{PASSWORD}@host.test/hook?token={TOKEN}")
    dump = _dump(exporter)
    assert "host.test/hook" in dump
    assert PASSWORD not in dump and TOKEN not in dump and "user:" not in dump


def test_exception_message_and_status_description_dropped() -> None:
    exporter = InMemorySpanExporter()
    provider = build_tracer_provider(_config(), exporter)
    with pytest.raises(ValueError):
        with provider.get_tracer("t").start_as_current_span("op"):
            raise ValueError(f"boom {PARAM}")
    dump = _dump(exporter)
    assert PARAM not in dump and "ValueError" in dump and "stacktrace" not in dump


def test_scrubbers() -> None:
    assert scrub_sql("INSERT INTO users (a) VALUES ('secret')") == "INSERT users"
    assert scrub_sql("select 1") == "SELECT"
    assert scrub_url("https://u:p@h:8443/a?b=c#d") == "https://h:8443/a"


def test_incoming_sampled_traceparent_does_not_force_tracing() -> None:
    exporter = InMemorySpanExporter()
    app = FastAPI()

    @app.get("/x")
    def x() -> dict:
        return {}

    engine = SimpleNamespace(sync_engine=create_engine("sqlite://"))
    setup_telemetry(app, engine, _config(ratio=0.0), exporter)
    try:
        headers = {"traceparent": "00-" + "1" * 32 + "-" + "2" * 16 + "-01"}
        assert TestClient(app).get("/x", headers=headers).status_code == 200
    finally:
        asyncio.run(shutdown_telemetry(app, engine))
    assert exporter.get_finished_spans() == ()


def test_setup_failure_is_logged_and_process_continues(monkeypatch, caplog) -> None:
    def boom(*_a, **_k):
        raise ValueError(f"bad endpoint {PASSWORD}")

    monkeypatch.setattr(telemetry, "build_tracer_provider", boom)
    with caplog.at_level(logging.ERROR, logger="apex.core.telemetry"):
        assert setup_telemetry_safely(None, SimpleNamespace(), _config()) is None
    assert "ValueError" in caplog.text and PASSWORD not in caplog.text


def test_shutdown_provider_is_bounded_and_off_the_loop() -> None:
    import time

    class Slow:
        def shutdown(self) -> None:
            time.sleep(1)

    async def run() -> float:
        ticks = 0

        async def ticker() -> None:
            nonlocal ticks
            while True:
                await asyncio.sleep(0.01)
                ticks += 1

        t = asyncio.create_task(ticker())
        start = time.monotonic()
        await shutdown_provider(Slow(), timeout=0.1)  # type: ignore[arg-type]
        elapsed = time.monotonic() - start
        t.cancel()
        assert ticks >= 3
        return elapsed

    assert asyncio.run(run()) < 0.8


def test_langfuse_basic_auth_over_remote_http_is_refused(caplog) -> None:
    secret = "sk" + "z" * 8
    cfg = SimpleNamespace(
        **{**_config(None).__dict__, "langfuse_host": "http://lf.example.com",
           "langfuse_public_key": "pk", "langfuse_secret_key": secret}
    )
    with caplog.at_level(logging.ERROR, logger="apex.core.telemetry"):
        assert telemetry.langfuse_exporter_config(cfg) is None
    assert secret not in caplog.text and "http://" in caplog.text
