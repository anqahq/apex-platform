"""OpenTelemetry tracing for the API, database and outgoing HTTP calls.

Opt-in: nothing is created, instrumented or exported unless an OTLP endpoint is configured.
Spans carry SQL statement text but never bound parameters, request/response bodies or headers.

The worker process can enable tracing the same way: call ``setup_telemetry(None, engine, settings)``.
"""

from typing import Any, Protocol

from fastapi import FastAPI
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased

EXCLUDED_URLS = "/health.*,/ready"
_TRACES_PATH = "/v1/traces"


class TelemetryConfig(Protocol):
    otel_exporter_otlp_endpoint: str | None
    otel_service_name: str
    otel_sample_ratio: float


def is_enabled(config: TelemetryConfig) -> bool:
    return bool(config.otel_exporter_otlp_endpoint)


def traces_url(endpoint: str) -> str:
    base = endpoint.rstrip("/")
    return base if base.endswith(_TRACES_PATH) else base + _TRACES_PATH


def build_tracer_provider(
    config: TelemetryConfig, exporter: SpanExporter | None = None
) -> TracerProvider:
    """Build a provider (not installed globally). With no ``exporter`` an OTLP/HTTP exporter to
    the configured endpoint is used; an injected exporter is processed synchronously."""
    provider = TracerProvider(
        resource=Resource.create({SERVICE_NAME: config.otel_service_name}),
        sampler=ParentBased(TraceIdRatioBased(config.otel_sample_ratio)),
    )
    if exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    elif config.otel_exporter_otlp_endpoint:
        otlp = OTLPSpanExporter(endpoint=traces_url(config.otel_exporter_otlp_endpoint))
        provider.add_span_processor(BatchSpanProcessor(otlp))
    return provider


def setup_telemetry(
    app: FastAPI | None,
    engine: Any,
    config: TelemetryConfig,
    exporter: SpanExporter | None = None,
) -> TracerProvider | None:
    """Instrument the app, the (async) engine and httpx. Returns the provider, or None (and does
    nothing at all) when tracing is not configured."""
    if not is_enabled(config):
        return None
    provider = build_tracer_provider(config, exporter)
    if app is not None:
        FastAPIInstrumentor.instrument_app(
            app, tracer_provider=provider, excluded_urls=EXCLUDED_URLS
        )
        app.state.tracer_provider = provider
    SQLAlchemyInstrumentor().instrument(
        engine=engine.sync_engine, tracer_provider=provider, enable_commenter=False
    )
    HTTPXClientInstrumentor().instrument(tracer_provider=provider)
    return provider


def shutdown_telemetry(app: FastAPI | None, engine: Any) -> None:
    """Undo ``setup_telemetry`` and flush pending spans. Safe when tracing was never set up."""
    if app is None:
        return
    provider = getattr(app.state, "tracer_provider", None)
    if provider is None:
        return
    FastAPIInstrumentor.uninstrument_app(app)
    SQLAlchemyInstrumentor().uninstrument()
    HTTPXClientInstrumentor().uninstrument()
    provider.shutdown()
    app.state.tracer_provider = None
