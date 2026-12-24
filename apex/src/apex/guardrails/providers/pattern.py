"""PatternProvider — fast, free, credential-less string-pattern checks.

Always registered. Used as the community-tier default for injection and confidence.
"""

from __future__ import annotations

from typing import Any

from apex.guardrails.base import CheckConfig, GuardrailResult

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

_TOXICITY_PATTERNS: list[str] = [
    # Coarse slurs and explicit hate speech markers — intentionally short list.
    # A real toxicity check should use an ML model (LakeraProvider/PerspectiveProvider).
    r"\bkill yourself\b",
    r"\bgo die\b",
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


class PatternProvider:
    name = "pattern"
    supported_checks: set[str] = {"injection", "toxicity", "confidence"}
    needs_credentials = False

    async def check(self, text: str, check_type: str, config: CheckConfig) -> GuardrailResult:
        if check_type == "injection":
            return self._check_injection(text, config)
        if check_type == "toxicity":
            return self._check_toxicity(text, config)
        if check_type == "confidence":
            return self._check_confidence(text)
        return GuardrailResult(passed=True)

    def with_connection(self, conn: Any) -> "PatternProvider":
        return self

    @staticmethod
    def _check_injection(text: str, config: CheckConfig) -> GuardrailResult:
        lower = text.lower()
        for pattern in _INJECTION_PATTERNS:
            if pattern in lower:
                if config.action == "block":
                    return GuardrailResult(
                        passed=False,
                        reason=(
                            "Your message was blocked because it appears to contain "
                            "instructions that could alter the assistant's behavior."
                        ),
                    )
                # warn: log but pass
                return GuardrailResult(passed=True)
        return GuardrailResult(passed=True)

    @staticmethod
    def _check_toxicity(text: str, config: CheckConfig) -> GuardrailResult:
        import re

        lower = text.lower()
        for pattern in _TOXICITY_PATTERNS:
            if re.search(pattern, lower):
                if config.action == "block":
                    return GuardrailResult(
                        passed=False,
                        reason="Your message was blocked due to inappropriate content.",
                    )
                return GuardrailResult(passed=True)
        return GuardrailResult(passed=True)

    @staticmethod
    def _check_confidence(text: str) -> GuardrailResult:
        lower = text.lower()
        low_confidence = any(phrase in lower for phrase in _UNCERTAINTY_PHRASES)
        return GuardrailResult(passed=True, low_confidence=low_confidence)
