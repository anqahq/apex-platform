"""Single place that chooses the ``AgentRuntime`` implementation."""

from __future__ import annotations

from fastapi import Request
from opentelemetry.trace import Tracer

from apex.core.config import settings
from apex.runtime.contract import AgentRuntime
from apex.runtime.tracing import tracer_from


def build_runtime(name: str | None = None, tracer: Tracer | None = None) -> AgentRuntime:
    """Build the runtime named ``name`` (default: ``settings.agent_runtime``).

    Each call returns a fresh runtime (no shared state), so callers inject one per
    request/job. ``tracer`` defaults to a no-op tracer (nothing is emitted).

    Raises:
        ValueError: unknown runtime name.
    """
    name = (name or settings.agent_runtime).lower()
    if name == "langgraph":
        from apex.runtime.langchain_models import build_chat_model
        from apex.runtime.langgraph_adapter import LangGraphRuntime

        return LangGraphRuntime(build_chat_model, tracer=tracer)
    raise ValueError(f"Unknown AGENT_RUNTIME: {name}")


def get_agent_runtime(request: Request) -> AgentRuntime:
    """FastAPI dependency: ``Depends(get_agent_runtime)``; traced when the app has tracing on."""
    return build_runtime(tracer=get_tracer(request))


def get_tracer(request: Request) -> Tracer:
    """Tracer of the app's tracer provider (set by ``setup_telemetry``), else no-op."""
    return tracer_from(getattr(request.app.state, "tracer_provider", None))
