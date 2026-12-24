"""NoopProvider — explicitly passes every check. Used to disable a check per-agent."""

from __future__ import annotations

from typing import Any

from apex.guardrails.base import CheckConfig, GuardrailResult


class NoopProvider:
    name = "noop"
    supported_checks: set[str] = {"injection", "toxicity", "off_topic", "confidence"}
    needs_credentials = False

    async def check(self, text: str, check_type: str, config: CheckConfig) -> GuardrailResult:
        return GuardrailResult(passed=True)

    def with_connection(self, conn: Any) -> "NoopProvider":
        return self
