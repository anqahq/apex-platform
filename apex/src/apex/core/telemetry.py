"""OpenTelemetry tracing for the API, database and outgoing HTTP calls.

Opt-in: nothing is created, instrumented or exported unless an OTLP endpoint is configured.
The generic OTLP export is scrubbed (``ScrubbingSpanProcessor``): SQL is reduced to operation and
table, exception messages/stack traces are dropped (the type stays) and URLs lose userinfo and query.
No bound parameters, request/response bodies or headers are recorded. Incoming ``traceparent``
sampling decisions are ignored: sampling is a local ratio per trace.

The worker process can enable tracing the same way: call ``setup_telemetry(None, engine, settings)``.
"""

import asyncio
import base64
import logging
import re
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlparse, urlunparse

from fastapi import FastAPI
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import Event, ReadableSpan, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
)
from opentelemetry.sdk.trace.sampling import TraceIdRatioBased

from opentelemetry.trace.status import Status

from apex.runtime.tracing import CHAT_SPAN, MODEL_SPAN, RUN_SPAN, TOOL_SPAN

logger = logging.getLogger(__name__)

LLM_SPAN_NAMES = frozenset({CHAT_SPAN, RUN_SPAN, MODEL_SPAN, TOOL_SPAN})
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_PLAINTEXT_OK_HOSTS = _LOCAL_HOSTS | {"host.docker.internal"}
EXCLUDED_URLS = "/health.*,/ready"
_TRACES_PATH = "/v1/traces"
EXPORT_TIMEOUT_SECONDS = 10
SHUTDOWN_TIMEOUT_SECONDS = 5.0
_SQL_KEYS = frozenset({"db.statement", "db.query.text"})
_URL_KEYS = frozenset({"http.url", "url.full", "http.target", "http.request.url"})
_DROPPED_KEYS = frozenset({"url.query"})
_SECRET_KEY_PARTS = ("api_key", "api-key", "apikey")
_EXCEPTION_KEEP = frozenset({"exception.type", "exception.escaped"})
_SQL_TABLE = re.compile(
    r"\b(?:from|into|update|join)\s+(?:only\s+)?([\w.\"]+)", re.IGNORECASE
)


class TelemetryConfig(Protocol):
    otel_exporter_otlp_endpoint: str | None
    otel_service_name: str
    otel_sample_ratio: float
    langfuse_host: str | None
    langfuse_public_key: str | None
    langfuse_secret_key: Any  # str | SecretStr | None


@dataclass(frozen=True)
class LangfuseExporterConfig:
    endpoint: str
    headers: dict[str, str]
    host: str


def secret_value(secret: Any) -> str | None:
    return secret.get_secret_value() if hasattr(secret, "get_secret_value") else secret


def langfuse_exporter_config(config: TelemetryConfig) -> LangfuseExporterConfig | None:
    """OTLP/HTTP exporter settings for Langfuse, or None unless host and both keys are set."""
    host, public, secret = (
        config.langfuse_host,
        config.langfuse_public_key,
        secret_value(config.langfuse_secret_key),
    )
    if not (host and public and secret):
        return None
    if host.lower().startswith("http://") and (urlparse(host).hostname or "") not in _PLAINTEXT_OK_HOSTS:
        logger.error("Langfuse host uses http:// and is not local: export stays disabled")
        return None
    token = base64.b64encode(f"{public}:{secret}".encode()).decode()
    return LangfuseExporterConfig(
        endpoint=host.rstrip("/") + "/api/public/otel",
        headers={"Authorization": f"Basic {token}"},
        host=host,
    )


def is_local_host(url: str) -> bool:
    return (urlparse(url).hostname or "") in _LOCAL_HOSTS


def scrub_sql(statement: str) -> str:
    """Operation and first table only, e.g. ``SELECT users``; never literals or parameters."""
    words = statement.split(None, 1)
    if not words:
        return ""
    table = _SQL_TABLE.search(statement)
    return f"{words[0].upper()} {table.group(1)}" if table else words[0].upper()


def scrub_url(url: str) -> str:
    """URL without userinfo, query and fragment."""
    try:
        parts = urlparse(url)
        host = parts.hostname or ""
        if ":" in host:
            host = f"[{host}]"
        netloc = host + (f":{parts.port}" if parts.port else "")
    except ValueError:
        return "<redacted>"
    return urlunparse((parts.scheme, netloc, parts.path, "", "", ""))


def scrub_attributes(attributes: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in (attributes or {}).items():
        if key in _DROPPED_KEYS or any(part in key.lower() for part in _SECRET_KEY_PARTS):
            continue
        if key in _SQL_KEYS and isinstance(value, str):
            value = scrub_sql(value)
        elif key in _URL_KEYS and isinstance(value, str):
            value = scrub_url(value)
        out[key] = value
    return out


def scrub_event(event: Event) -> Event:
    attributes = scrub_attributes(event.attributes)
    if event.name == "exception":
        attributes = {k: v for k, v in attributes.items() if k in _EXCEPTION_KEEP}
    return Event(event.name, attributes, event.timestamp)


def scrub_span(span: ReadableSpan) -> ReadableSpan:
    """Copy of ``span`` without SQL literals, exception messages/traces or URL secrets."""
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=scrub_attributes(span.attributes),
        events=[scrub_event(e) for e in span.events],
        links=span.links,
        kind=span.kind,
        instrumentation_scope=span.instrumentation_scope,
        status=Status(span.status.status_code),
        start_time=span.start_time,
        end_time=span.end_time,
    )


class ScrubbingSpanProcessor(SpanProcessor):
    """Forwards scrubbed copies of finished spans to the wrapped processor."""

    def __init__(self, inner: SpanProcessor) -> None:
        self._inner = inner

    def on_start(self, span: Any, parent_context: Any = None) -> None:
        self._inner.on_start(span, parent_context)

    def on_end(self, span: ReadableSpan) -> None:
        self._inner.on_end(scrub_span(span))

    def shutdown(self) -> None:
        self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._inner.force_flush(timeout_millis)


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
        sampler=TraceIdRatioBased(config.otel_sample_ratio),
    )
    if exporter is not None:
        provider.add_span_processor(ScrubbingSpanProcessor(SimpleSpanProcessor(exporter)))
    elif config.otel_exporter_otlp_endpoint:
        otlp = OTLPSpanExporter(
            endpoint=traces_url(config.otel_exporter_otlp_endpoint),
            timeout=EXPORT_TIMEOUT_SECONDS,
        )
        provider.add_span_processor(ScrubbingSpanProcessor(BatchSpanProcessor(otlp)))
    langfuse = langfuse_exporter_config(config)
    if langfuse_exporter is not None:
        provider.add_span_processor(
            LLMSpanFilter(SimpleSpanProcessor(langfuse_exporter))
        )
    elif langfuse is not None:
        if not is_local_host(langfuse.host):
            logger.warning("Langfuse host is not local: LLM traces leave this host")
        langfuse_otlp = OTLPSpanExporter(
            endpoint=traces_url(langfuse.endpoint),
            headers=langfuse.headers,
            timeout=EXPORT_TIMEOUT_SECONDS,
        )
        provider.add_span_processor(LLMSpanFilter(BatchSpanProcessor(langfuse_otlp)))
    return provider


def setup_telemetry(
    app: FastAPI | None,
    engine: Any,
    config: TelemetryConfig,
    exporter: SpanExporter | None = None,
    langfuse_exporter: SpanExporter | None = None,
    instrument_db: bool = True,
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
    if instrument_db:
        SQLAlchemyInstrumentor().instrument(
            engine=engine.sync_engine, tracer_provider=provider, enable_commenter=False
        )
    HTTPXClientInstrumentor().instrument(tracer_provider=provider)
    return provider


def setup_telemetry_safely(
    app: FastAPI | None, engine: Any, config: TelemetryConfig, **kwargs: Any
) -> TracerProvider | None:
    """``setup_telemetry`` that never raises: on failure log the error type and run untraced."""
    try:
        return setup_telemetry(app, engine, config, **kwargs)
    except Exception as exc:  # noqa: BLE001 - tracing must never stop the process
        logger.error("Tracing setup failed (%s); continuing without tracing", type(exc).__name__)
        if app is not None:
            app.state.tracer_provider = None
        return None


async def shutdown_provider(
    provider: TracerProvider | None, timeout: float = SHUTDOWN_TIMEOUT_SECONDS
) -> None:
    """Flush and stop ``provider`` off the event loop, waiting at most ``timeout`` seconds."""
    if provider is None:
        return
    try:
        await asyncio.wait_for(asyncio.to_thread(provider.shutdown), timeout)
    except Exception as exc:  # noqa: BLE001 - includes TimeoutError
        logger.warning("Tracer provider shutdown incomplete (%s)", type(exc).__name__)


async def shutdown_telemetry(app: FastAPI | None, engine: Any) -> None:
    """Undo ``setup_telemetry`` and flush pending spans. Safe when tracing was never set up."""
    if app is None:
        return
    provider = getattr(app.state, "tracer_provider", None)
    if provider is None:
        return
    FastAPIInstrumentor.uninstrument_app(app)
    SQLAlchemyInstrumentor().uninstrument()
    HTTPXClientInstrumentor().uninstrument()
    app.state.tracer_provider = None
    await shutdown_provider(provider)
