"""Tracing is opt-in; when on, requests, DB queries and httpx calls land in one trace."""

from types import SimpleNamespace

import asyncio

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from apex.core.telemetry import (
    build_tracer_provider,
    setup_telemetry,
    shutdown_telemetry,
)


def _config(
    endpoint: str | None, ratio: float = 1.0, **langfuse: str | None
) -> SimpleNamespace:
    return SimpleNamespace(
        otel_exporter_otlp_endpoint=endpoint,
        otel_service_name="apex-test",
        otel_sample_ratio=ratio,
        langfuse_host=langfuse.get("host"),
        langfuse_public_key=langfuse.get("public"),
        langfuse_secret_key=langfuse.get("secret"),
    )


def _build_app(sync_engine, provider_holder: dict) -> FastAPI:
    app = FastAPI()

    @app.get("/work")
    def work() -> dict:
        with sync_engine.connect() as conn:
            conn.execute(text("select :secret"), {"secret": "s3cret-value"})
        client = httpx.Client(
            transport=httpx.MockTransport(lambda r: httpx.Response(200))
        )
        # MockTransport is not an HTTPTransport, so the global patch skips it: instrument the client
        HTTPXClientInstrumentor().instrument_client(
            client, tracer_provider=provider_holder["p"]
        )
        client.get("http://upstream.test/ping", headers={"Authorization": "Bearer tok"})
        return {"ok": True}

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    return app


@pytest.fixture
def sync_engine():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    yield engine
    engine.dispose()


def test_enabled_traces_request_db_and_http_in_one_trace(sync_engine) -> None:
    exporter = InMemorySpanExporter()
    holder: dict = {}
    app = _build_app(sync_engine, holder)
    engine = SimpleNamespace(sync_engine=sync_engine)
    holder["p"] = setup_telemetry(
        app, engine, _config("http://collector:4318"), exporter
    )
    assert holder["p"] is not None
    assert HTTPXClientInstrumentor().is_instrumented_by_opentelemetry
    try:
        assert TestClient(app).get("/work").status_code == 200
        assert TestClient(app).get("/health").status_code == 200
    finally:
        asyncio.run(shutdown_telemetry(app, engine))

    spans = exporter.get_finished_spans()
    server = [s for s in spans if s.kind == SpanKind.SERVER]
    assert len(server) == 1, [s.name for s in spans]  # /health is excluded
    db = [s for s in spans if s.attributes.get("db.system") == "sqlite"]
    http = [s for s in spans if s.kind == SpanKind.CLIENT and s not in db]
    assert db and http
    trace_ids = {
        server[0].context.trace_id,
        db[-1].context.trace_id,
        http[0].context.trace_id,
    }
    assert len(trace_ids) == 1

    dumped = repr([(s.name, dict(s.attributes)) for s in spans])
    assert "s3cret-value" not in dumped
    assert "Bearer tok" not in dumped


def test_disabled_installs_nothing(sync_engine) -> None:
    exporter = InMemorySpanExporter()
    app = _build_app(sync_engine, {"p": None})
    engine = SimpleNamespace(sync_engine=sync_engine)
    before = trace.get_tracer_provider()
    assert setup_telemetry(app, engine, _config(None), exporter) is None
    assert TestClient(app).get("/work").status_code == 200
    assert exporter.get_finished_spans() == ()
    assert trace.get_tracer_provider() is before
    assert not hasattr(app.state, "tracer_provider")
    assert not getattr(app, "_is_instrumented_by_opentelemetry", False)


def test_sample_ratio_zero_drops_spans() -> None:
    exporter = InMemorySpanExporter()
    provider = build_tracer_provider(_config("http://c:4318", ratio=0.0), exporter)
    with provider.get_tracer("t").start_as_current_span("root"):
        pass
    assert exporter.get_finished_spans() == ()
