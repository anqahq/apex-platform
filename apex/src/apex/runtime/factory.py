"""Single place that chooses the default ``AgentRuntime`` implementation."""

from __future__ import annotations

from apex.runtime.contract import AgentRuntime


def build_runtime() -> AgentRuntime:
    """Default runtime for services that were not handed one (swapped in E3-T4/T5)."""
    from apex.runtime.conduit_adapter import ConduitRuntime

    return ConduitRuntime()
