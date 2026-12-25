"""OpenTelemetry tracing for the API, database and outgoing HTTP calls.

Opt-in: nothing is created, instrumented or exported unless an OTLP endpoint is configured.
Spans carry SQL statement text but never bound parameters, request/response bodies or headers.

The worker process can enable tracing the same way: call ``setup_telemetry(None, engine, settings)``.
"""

import base64
import logging
from dataclasses import dataclass
from urllib.parse import urlparse
from typing import Any, Protocol

from fastapi import FastAPI
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
)
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased

from apex.runtime.tracing import CHAT_SPAN, MODEL_SPAN, RUN_SPAN, TOOL_SPAN

logger = logging.getLogger(__name__)

LLM_SPAN_NAMES = frozenset({CHAT_SPAN, RUN_SPAN, MODEL_SPAN, TOOL_SPAN})
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
EXCLUDED_URLS = "/health.*,/ready"
_TRACES_PATH = "/v1/traces"


class TelemetryConfig(Protocol):
    otel_exporter_otlp_endpoint: str | None
    otel_service_name: str
    otel_sample_ratio: float
    langfuse_host: str | None
    langfuse_public_key: str | None
    langfuse_secret_key: str | None


@dataclass(frozen=True)
class LangfuseExporterConfig:
    endpoint: str
    headers: dict[str, str]
    host: str


def langfuse_exporter_config(config: TelemetryConfig) -> LangfuseExporterConfig | None:
    """OTLP/HTTP exporter settings for Langfuse, or None unless host and both keys are set."""
    host, public, secret = (
        config.langfuse_host,
        config.langfuse_public_key,
        config.langfuse_secret_key,
    )
    if not (host and public and secret):
        return None
    token = base64.b64encode(f"{public}:{secret}".encode()).decode()
    return LangfuseExporterConfig(
        endpoint=host.rstrip("/") + "/api/public/otel",
        headers={"Authorization": f"Basic {token}"},
        host=host,
    )


def is_local_host(url: str) -> bool:
    return (urlparse(url).hostname or "") in _LOCAL_HOSTS


class LLMSpanFilter(SpanProcessor):
    """Forwards only the Apex LLM spans to the wrapped processor."""

    def __init__(self, inner: SpanProcessor) -> None:
        self._inner = inner

    def on_start(self, span: Any, parent_context: Any = None) -> None:
        if span.name in LLM_SPAN_NAMES:
            self._inner.on_start(span, parent_context)

    def on_end(self, span: ReadableSpan) -> None:
        if span.name in LLM_SPAN_NAMES:
            self._inner.on_end(span)

    def shutdown(self) -> None:
        self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._inner.force_flush(timeout_millis)


def is_enabled(config: TelemetryConfig) -> bool:
    return (
        bool(config.otel_exporter_otlp_endpoint)
        or langfuse_exporter_config(config) is not None
    )


def traces_url(endpoint: str) -> str:
    base = endpoint.rstrip("/")
    return base if base.endswith(_TRACES_PATH) else base + _TRACES_PATH


def build_tracer_provider(
    config: TelemetryConfig,
    exporter: SpanExporter | None = None,
    langfuse_exporter: SpanExporter | None = None,
) -> TracerProvider:
    """Build a provider (not installed globally). With no ``exporter`` an OTLP/HTTP exporter to
    the configured endpoint is used; an injected exporter is processed synchronously. Langfuse,
    when configured (or via ``langfuse_exporter``), gets a second processor with LLM spans only."""
    provider = TracerProvider(
        resource=Resource.create({SERVICE_NAME: config.otel_service_name}),
        sampler=ParentBased(TraceIdRatioBased(config.otel_sample_ratio)),
    )
    if exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    elif config.otel_exporter_otlp_endpoint:
        otlp = OTLPSpanExporter(endpoint=traces_url(config.otel_exporter_otlp_endpoint))
        provider.add_span_processor(BatchSpanProcessor(otlp))
    langfuse = langfuse_exporter_config(config)
    if langfuse_exporter is not None:
        provider.add_span_processor(
            LLMSpanFilter(SimpleSpanProcessor(langfuse_exporter))
        )
    elif langfuse is not None:
        if not is_local_host(langfuse.host):
            logger.warning("Langfuse host is not local: LLM traces leave this host")
        langfuse_otlp = OTLPSpanExporter(
            endpoint=traces_url(langfuse.endpoint), headers=langfuse.headers
        )
        provider.add_span_processor(LLMSpanFilter(BatchSpanProcessor(langfuse_otlp)))
    return provider


def setup_telemetry(
    app: FastAPI | None,
    engine: Any,
    config: TelemetryConfig,
    exporter: SpanExporter | None = None,
    langfuse_exporter: SpanExporter | None = None,
) -> TracerProvider | None:
    """Instrument the app, the (async) engine and httpx. Returns the provider, or None (and does
    nothing at all) when tracing is not configured."""
    if not is_enabled(config):
        return None
    provider = build_tracer_provider(config, exporter, langfuse_exporter)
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
