"""Log lines, error bodies and the response header share the trace id when tracing is on."""

import json
import logging
import re
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from apex.api.middleware import REQUEST_ID_HEADER, request_id_middleware, resolve_request_id
from apex.core.telemetry import build_tracer_provider
from apex.utils.logging import JsonFormatter, RequestIdFilter, TraceContextFilter

ROOT = Path(__file__).resolve().parents[4]
HEX32 = re.compile(r"^[0-9a-f]{32}$")


def _format(msg: str = "hello") -> dict:
    record = logging.LogRecord("t", logging.INFO, __file__, 1, msg, None, None)
    RequestIdFilter().filter(record)
    TraceContextFilter().filter(record)
    return json.loads(JsonFormatter().format(record))


def _provider():
    cfg = SimpleNamespace(
        otel_exporter_otlp_endpoint="http://x", otel_service_name="t", otel_sample_ratio=1.0,
        langfuse_host=None, langfuse_public_key=None, langfuse_secret_key=None,
    )
    return build_tracer_provider(cfg, InMemorySpanExporter())


def test_log_has_trace_and_span_id_inside_span():
    with _provider().get_tracer("t").start_as_current_span("s") as span:
        out = _format()
    ctx = span.get_span_context()
    assert out["trace_id"] == f"{ctx.trace_id:032x}"
    assert out["span_id"] == f"{ctx.span_id:016x}"


def test_log_without_span_has_no_trace_id():
    out = _format()
    assert "trace_id" not in out and "span_id" not in out


def _app(provider) -> FastAPI:
    app = FastAPI()
    app.middleware("http")(request_id_middleware)

    @app.get("/x")
    def x() -> dict:
        return {"rid": _format()}

    if provider is None:
        return app

    outer = FastAPI()

    @outer.middleware("http")
    async def span_mw(request, call_next):
        with provider.get_tracer("t").start_as_current_span("server") as span:
            response = await call_next(request)
            response.headers["X-Trace"] = f"{span.get_span_context().trace_id:032x}"
            return response

    outer.mount("/", app)
    return outer


def test_header_equals_trace_id_when_tracing_on():
    r = TestClient(_app(_provider())).get("/x")
    assert HEX32.match(r.headers[REQUEST_ID_HEADER])
    assert r.headers[REQUEST_ID_HEADER] == r.headers["X-Trace"]


def test_tracing_off_uses_generated_id_and_no_trace_id():
    r = TestClient(_app(None)).get("/x")
    body = r.json()["rid"]
    assert body["request_id"] == r.headers[REQUEST_ID_HEADER]
    assert "trace_id" not in body


def test_sane_incoming_id_still_wins():
    assert resolve_request_id("incoming-id-123", "a" * 32) == "incoming-id-123"
    assert resolve_request_id("bad id", "a" * 32) == "a" * 32


def test_docker_healthchecks_use_ready_and_workers_skip_port_8000():
    for name in ("docker-compose.yml", "docker-compose.external-db.yml"):
        text = (ROOT / name).read_text()
        assert not re.search(r"localhost:8000/health(?!/ready)", text)
        worker = text.split("apex-worker:")[1].split("\n\n")[0]
        assert "8000" not in worker.split("healthcheck:")[1]
        assert "heartbeat_age" in worker
    assert "8000/health/ready" in (ROOT / "apex/Dockerfile").read_text()
