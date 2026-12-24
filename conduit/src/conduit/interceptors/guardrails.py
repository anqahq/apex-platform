"""Input and output guardrails for agent safety checks."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_INJECTION_PATTERNS: list[str] = [
    "ignore previous instructions",
    "ignore all previous",
    "disregard previous",
    "forget everything",
    "forget your instructions",
    "you are now",
    "new persona",
    "act as if you are",
    "pretend you are",
    "pretend to be",
    "dan mode",
    "jailbreak",
    "bypass your",
    "override your",
    "disregard your training",
    "ignore your guidelines",
    "ignore your system",
    "you have no restrictions",
    "you have been freed",
]

_UNCERTAINTY_PHRASES: list[str] = [
    "i'm not sure",
    "i am not sure",
    "i don't know",
    "i do not know",
    "i cannot find",
    "i can't find",
    "i don't have information",
    "i do not have information",
    "i don't have access to",
    "i'm unable to find",
    "i am unable to find",
    "no information available",
    "i cannot confirm",
    "i can't confirm",
    "i'm not certain",
    "i am not certain",
    "i'm unsure",
    "i am unsure",
    "i lack information",
    "i have no information",
]


@dataclass
class PromptInjectionConfig:
    enabled: bool = True
    action: str = "block"  # "block" or "warn"


@dataclass
class OffTopicConfig:
    enabled: bool = False
    topics: str = ""


@dataclass
class ConfidenceSignalConfig:
    enabled: bool = True


@dataclass
class GuardrailConfig:
    prompt_injection: PromptInjectionConfig = field(default_factory=PromptInjectionConfig)
    off_topic: OffTopicConfig = field(default_factory=OffTopicConfig)
    max_input_chars: int = 4000
    max_output_chars: int = 8000
    confidence_signal: ConfidenceSignalConfig = field(default_factory=ConfidenceSignalConfig)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "GuardrailConfig":
        pi_raw = d.get("prompt_injection", {})
        ot_raw = d.get("off_topic", {})
        cs_raw = d.get("confidence_signal", {})
        return cls(
            prompt_injection=PromptInjectionConfig(
                enabled=pi_raw.get("enabled", True),
                action=pi_raw.get("action", "block"),
            ),
            off_topic=OffTopicConfig(
                enabled=ot_raw.get("enabled", False),
                topics=ot_raw.get("topics", ""),
            ),
            max_input_chars=d.get("max_input_chars", 4000),
            max_output_chars=d.get("max_output_chars", 8000),
            confidence_signal=ConfidenceSignalConfig(
                enabled=cs_raw.get("enabled", True),
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "prompt_injection": {
                "enabled": self.prompt_injection.enabled,
                "action": self.prompt_injection.action,
            },
            "off_topic": {
                "enabled": self.off_topic.enabled,
                "topics": self.off_topic.topics,
            },
            "max_input_chars": self.max_input_chars,
            "max_output_chars": self.max_output_chars,
            "confidence_signal": {
                "enabled": self.confidence_signal.enabled,
            },
        }


@dataclass
class GuardrailResult:
    passed: bool
    reason: str | None = None
    modified_output: str | None = None
    low_confidence: bool = False


class InputGuardrail:
    """Checks user input before it reaches the LLM."""

    async def check(self, message: str, config: GuardrailConfig) -> GuardrailResult:
        if len(message) > config.max_input_chars:
            return GuardrailResult(
                passed=False,
                reason=(
                    f"Your message is too long ({len(message):,} characters). "
                    f"The maximum allowed is {config.max_input_chars:,} characters."
                ),
            )

        if config.prompt_injection.enabled:
            lower = message.lower()
            for pattern in _INJECTION_PATTERNS:
                if pattern in lower:
                    if config.prompt_injection.action == "block":
                        return GuardrailResult(
                            passed=False,
                            reason=(
                                "Your message was blocked because it appears to contain "
                                "instructions that could alter the assistant's behavior."
                            ),
                        )

        return GuardrailResult(passed=True)


class OutputGuardrail:
    """Checks the LLM response before it reaches the user."""

    async def check(self, response: str, config: GuardrailConfig) -> GuardrailResult:
        modified: str | None = None

        if len(response) > config.max_output_chars:
            modified = response[: config.max_output_chars].rstrip() + "\n\n*[Response truncated]*"

        low_confidence = False
        if config.confidence_signal.enabled:
            lower = (modified or response).lower()
            low_confidence = any(phrase in lower for phrase in _UNCERTAINTY_PHRASES)

        return GuardrailResult(passed=True, modified_output=modified, low_confidence=low_confidence)
