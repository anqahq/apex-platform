"""Langfuse export: config mapping, LLM-span filter, independence from the generic OTLP export."""

import base64
import logging
from types import SimpleNamespace

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from apex.core.telemetry import (
    LLM_SPAN_NAMES,
    build_tracer_provider,
    is_enabled,
    langfuse_exporter_config,
    setup_telemetry,
)


def _config(endpoint=None, host=None, public=None, secret=None) -> SimpleNamespace:
    return SimpleNamespace(
        otel_exporter_otlp_endpoint=endpoint,
        otel_service_name="apex-test",
        otel_sample_ratio=1.0,
        langfuse_host=host,
        langfuse_public_key=public,
        langfuse_secret_key=secret,
    )


def test_config_maps_url_and_basic_auth() -> None:
    cfg = langfuse_exporter_config(
        _config(host="http://localhost:3100/", public="pk", secret="sk")
    )
    assert cfg is not None
    assert cfg.endpoint == "http://localhost:3100/api/public/otel"
    expected = base64.b64encode(b"pk:sk").decode()
    assert cfg.headers == {"Authorization": f"Basic {expected}"}


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"host": "http://h", "public": "pk"},
        {"host": "http://h", "secret": "sk"},
        {"public": "pk", "secret": "sk"},
        {"host": "", "public": "pk", "secret": "sk"},
    ],
)
def test_disabled_when_any_value_missing(kwargs) -> None:
    config = _config(**kwargs)
    assert langfuse_exporter_config(config) is None
    assert not is_enabled(config)
    assert setup_telemetry(None, SimpleNamespace(), config) is None


def test_filter_keeps_only_llm_spans() -> None:
    langfuse = InMemorySpanExporter()
    provider = build_tracer_provider(
        _config(host="http://h", public="pk", secret="sk"), langfuse_exporter=langfuse
    )
    tracer = provider.get_tracer("t")
    names = ["apex.chat", "apex.run", "gen_ai.chat", "apex.tool", "SELECT 1", "GET /x"]
    for name in names:
        with tracer.start_as_current_span(name):
            pass
    assert {s.name for s in langfuse.get_finished_spans()} == set(LLM_SPAN_NAMES)
    assert LLM_SPAN_NAMES == {"apex.chat", "apex.run", "gen_ai.chat", "apex.tool"}


def test_generic_and_langfuse_exports_are_independent() -> None:
    generic, langfuse = InMemorySpanExporter(), InMemorySpanExporter()
    provider = build_tracer_provider(
        _config(endpoint="http://c:4318", host="http://h", public="pk", secret="sk"),
        generic,
        langfuse,
    )
    tracer = provider.get_tracer("t")
    for name in ["apex.chat", "SELECT 1"]:
        with tracer.start_as_current_span(name):
            pass
    assert [s.name for s in generic.get_finished_spans()] == ["apex.chat", "SELECT 1"]
    assert [s.name for s in langfuse.get_finished_spans()] == ["apex.chat"]


def test_langfuse_only_does_not_feed_generic_exporter() -> None:
    langfuse = InMemorySpanExporter()
    provider = build_tracer_provider(
        _config(host="http://h", public="pk", secret="sk"), langfuse_exporter=langfuse
    )
    with provider.get_tracer("t").start_as_current_span("apex.run"):
        pass
    assert len(langfuse.get_finished_spans()) == 1


@pytest.mark.parametrize(
    ("host", "warns"),
    [
        ("http://localhost:3100", False),
        ("http://127.0.0.1:3100", False),
        ("https://lf.example.com", True),
    ],
)
def test_warns_once_when_host_not_local(host, warns, caplog) -> None:
    with caplog.at_level(logging.WARNING, logger="apex.core.telemetry"):
        build_tracer_provider(_config(host=host, public="pk", secret="sk"))
    records = [r for r in caplog.records if "leave this host" in r.getMessage()]
    assert len(records) == (1 if warns else 0)
    assert all("sk" not in r.getMessage() for r in records)
