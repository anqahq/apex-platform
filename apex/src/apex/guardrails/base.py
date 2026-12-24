"""Guardrail provider protocol and shared types."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


@dataclass
class CheckConfig:
    enabled: bool = True
    action: str = "block"       # "block" | "warn"
    threshold: float = 0.5
    topics: str = ""            # for off_topic
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class GuardrailResult:
    passed: bool
    reason: str | None = None
    modified_output: str | None = None
    low_confidence: bool = False


@runtime_checkable
class GuardrailProvider(Protocol):
    name: str
    supported_checks: set[str]
    needs_credentials: bool

    async def check(
        self,
        text: str,
        check_type: str,
        config: CheckConfig,
    ) -> GuardrailResult: ...

    def with_connection(self, conn: Any) -> "GuardrailProvider": ...
