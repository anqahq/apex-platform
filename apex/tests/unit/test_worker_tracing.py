"""The worker's runtimes and the schedule tick's chat service share the worker's tracer."""

from types import SimpleNamespace

from opentelemetry.sdk.trace import TracerProvider

from apex.jobs.handlers import default_chat_service_builder
from apex.runtime.tracing import tracer_from
from apex.worker import traced_runtime_factory


def test_chat_service_and_runtime_share_the_tracer() -> None:
    tracer = tracer_from(TracerProvider())
    ctx = SimpleNamespace(runtime_factory=traced_runtime_factory(tracer))
    builder = default_chat_service_builder(
        None, lambda: {"vector_store": None, "embedding": None}, tracer  # type: ignore[arg-type]
    )
    svc = builder(None, ctx)  # type: ignore[arg-type]
    assert svc.tracer is tracer
    assert svc.runtime._tracer is tracer  # type: ignore[attr-defined]
