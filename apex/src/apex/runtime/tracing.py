"""Span attribute builders for LLM tracing (OpenTelemetry GenAI + Langfuse attribute names).

Pure functions only. Attributes never carry prompts, completions, tool arguments/results,
API keys or base URLs: only ids, names, counts and numbers.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from opentelemetry import trace
from opentelemetry.trace import Span, Tracer
from opentelemetry.trace.status import Status, StatusCode

from apex.runtime.contract import ModelSpec, Usage

Attributes = dict[str, Any]

CHAT_SPAN = "apex.chat"
RUN_SPAN = "apex.run"
MODEL_SPAN = "gen_ai.chat"
TOOL_SPAN = "apex.tool"


def noop_tracer() -> Tracer:
    """Tracer that records and exports nothing (the default)."""
    return trace.NoOpTracer()


def tracer_from(provider: Any | None) -> Tracer:
    """Tracer of ``provider`` (an OpenTelemetry ``TracerProvider``), or the no-op tracer."""
    return provider.get_tracer("apex") if provider is not None else noop_tracer()


def usage_attributes(usage: Usage | None) -> Attributes:
    """Token usage as GenAI attributes; cache fields only when the provider reported them."""
    if usage is None:
        return {}
    attrs: Attributes = {
        "gen_ai.usage.input_tokens": usage.input_tokens,
        "gen_ai.usage.output_tokens": usage.output_tokens,
        "apex.usage.total_tokens": usage.total_tokens,
    }
    if usage.cache_read_tokens is not None:
        attrs["gen_ai.usage.cache_read.input_tokens"] = usage.cache_read_tokens
    if usage.cache_creation_tokens is not None:
        attrs["gen_ai.usage.cache_creation.input_tokens"] = usage.cache_creation_tokens
    return attrs


def model_attributes(spec: ModelSpec) -> Attributes:
    """Model identity only (no key, no base URL)."""
    return {
        "gen_ai.operation.name": "chat",
        "gen_ai.system": spec.provider.lower(),
        "gen_ai.provider.name": spec.provider.lower(),
        "gen_ai.request.model": spec.model_id,
        "langfuse.observation.type": "generation",
        "langfuse.observation.model.name": spec.model_id,
    }


def tool_attributes(name: str, success: bool) -> Attributes:
    return {
        "gen_ai.tool.name": name,
        "gen_ai.operation.name": "execute_tool",
        "langfuse.observation.type": "tool",
        "apex.tool.success": success,
    }


def run_attributes(usage: Usage, iterations: int) -> Attributes:
    return {**usage_attributes(usage), "apex.run.iterations": iterations}


def chat_attributes(
    org_id: UUID | str, agent_id: UUID | str, conversation_id: UUID | str | None
) -> Attributes:
    """Request tags: ids only. The conversation id doubles as the Langfuse session id."""
    attrs: Attributes = {
        "apex.org_id": str(org_id),
        "apex.agent_id": str(agent_id),
        "langfuse.trace.tags": [f"org:{org_id}", f"agent:{agent_id}"],
        "langfuse.trace.metadata.org_id": str(org_id),
        "langfuse.trace.metadata.agent_id": str(agent_id),
    }
    if conversation_id is not None:
        attrs["apex.conversation_id"] = str(conversation_id)
        attrs["langfuse.session.id"] = str(conversation_id)
    return attrs


def set_attributes(span: Span, attrs: Mapping[str, Any]) -> None:
    span.set_attributes(dict(attrs))


def record_error(span: Span, error: BaseException) -> None:
    """Mark the span failed with the error type only (messages may echo user text)."""
    span.set_attribute("error.type", type(error).__name__)
    span.set_status(Status(StatusCode.ERROR))
