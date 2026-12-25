"""Single place that chooses the ``AgentRuntime`` implementation."""

from __future__ import annotations

from apex.core.config import settings
from apex.runtime.contract import AgentRuntime


def build_runtime(name: str | None = None) -> AgentRuntime:
    """Build the runtime named ``name`` (default: ``settings.agent_runtime``).

    Each call returns a fresh runtime (no shared state), so callers inject one per
    request/job.

    Raises:
        ValueError: unknown runtime name.
    """
    name = (name or settings.agent_runtime).lower()
    if name == "conduit":
        from apex.runtime.conduit_adapter import ConduitRuntime

        return ConduitRuntime()
    if name == "langgraph":
        from apex.runtime.langchain_models import build_chat_model
        from apex.runtime.langgraph_adapter import LangGraphRuntime

        return LangGraphRuntime(build_chat_model)
    raise ValueError(f"Unknown AGENT_RUNTIME: {name}")


def get_agent_runtime() -> AgentRuntime:
    """FastAPI dependency: ``Depends(get_agent_runtime)``."""
    return build_runtime()
