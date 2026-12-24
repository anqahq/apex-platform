"""GuardrailService — orchestrates per-check provider resolution and execution."""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from apex.guardrails.base import CheckConfig, GuardrailProvider, GuardrailResult
from apex.guardrails.registry import ProviderRegistry
from apex.repositories.connection_repository import ConnectionRepository

logger = logging.getLogger(__name__)

# Checks that run on input (before LLM)
_INPUT_CHECKS = ("injection", "toxicity", "off_topic")
# Checks that run on output (after LLM)
_OUTPUT_CHECKS = ("confidence",)


class GuardrailService:
    def __init__(
        self,
        registry: ProviderRegistry,
        connection_repo: ConnectionRepository,
    ) -> None:
        self.registry = registry
        self.connection_repo = connection_repo

    async def check_input(
        self,
        message: str,
        agent: Any,
        org_id: UUID,
        model: Any = None,
    ) -> GuardrailResult:
        """Run all enabled input checks. Short-circuits on first failure."""
        config = self._parse_config(agent.guardrail_config)
        if not config:
            return GuardrailResult(passed=True)

        max_chars: int = config.get("max_input_chars", 4000)
        if len(message) > max_chars:
            return GuardrailResult(
                passed=False,
                reason=(
                    f"Your message is too long ({len(message):,} characters). "
                    f"The maximum allowed is {max_chars:,} characters."
                ),
            )

        checks: dict[str, Any] = config.get("checks", {})

        for check_type in _INPUT_CHECKS:
            check_cfg = checks.get(check_type, {})
            if not check_cfg.get("enabled", False):
                continue

            provider_name: str = check_cfg.get("provider", "pattern")

            # LLM-based off-topic: handled inline since it needs the agent's model
            if check_type == "off_topic" and provider_name == "llm":
                topics: str = check_cfg.get("topics", "").strip()
                if topics and model is not None:
                    is_off_topic = await self._check_off_topic_llm(message, topics, model)
                    if is_off_topic:
                        return GuardrailResult(
                            passed=False,
                            reason=(
                                "Your message appears to be off-topic for this assistant. "
                                f"This assistant is configured to handle: {topics}"
                            ),
                        )
                continue

            provider = await self._resolve(provider_name, check_type, org_id)
            result = await provider.check(
                message,
                check_type,
                CheckConfig(
                    enabled=True,
                    action=check_cfg.get("action", "block"),
                    threshold=float(check_cfg.get("threshold", 0.5)),
                    topics=check_cfg.get("topics", ""),
                ),
            )
            if not result.passed:
                return result

        return GuardrailResult(passed=True)

    async def check_output(
        self,
        response: str,
        agent: Any,
        org_id: UUID,
    ) -> GuardrailResult:
        """Run all enabled output checks. Aggregates truncation + confidence signal."""
        config = self._parse_config(agent.guardrail_config)
        if not config:
            return GuardrailResult(passed=True)

        modified: str | None = None
        max_chars: int = config.get("max_output_chars", 8000)
        if len(response) > max_chars:
            modified = response[:max_chars].rstrip() + "\n\n*[Response truncated]*"

        checks: dict[str, Any] = config.get("checks", {})
        low_confidence = False

        conf_cfg = checks.get("confidence", {})
        if conf_cfg.get("enabled", True):
            provider_name = conf_cfg.get("provider", "pattern")
            provider = await self._resolve(provider_name, "confidence", org_id)
            result = await provider.check(
                modified or response,
                "confidence",
                CheckConfig(enabled=True),
            )
            low_confidence = result.low_confidence

        return GuardrailResult(passed=True, modified_output=modified, low_confidence=low_confidence)

    async def _resolve(
        self, provider_name: str, check_type: str, org_id: UUID
    ) -> GuardrailProvider:
        provider = self.registry.get(provider_name)
        if provider is None:
            logger.warning(
                "Provider '%s' not in registry, falling back to pattern", provider_name
            )
            provider = self.registry.get("pattern") or self.registry.get("noop")

        if provider is not None and provider.needs_credentials:
            conn = await self.connection_repo.get_guardrail_connection(org_id, provider_name)
            if conn:
                provider = provider.with_connection(conn)
            else:
                logger.warning(
                    "No guardrail connection for provider '%s' in org %s, skipping",
                    provider_name,
                    org_id,
                )
                return self.registry.get("noop") or _FallbackPassProvider()

        return provider or _FallbackPassProvider()

    @staticmethod
    async def _check_off_topic_llm(message: str, topics: str, model: Any) -> bool:
        """Returns True if the message is off-topic (block). Fails open on error."""
        from conduit.schema.messages import Message as ConduitMessage
        from conduit.schema.options import ChatOptions

        prompt = (
            f"You are a strict message classifier. An assistant has been configured to only "
            f"discuss: {topics}\n\n"
            f"Does the following message relate to those topics? "
            f"Reply with only 'yes' (on-topic) or 'no' (off-topic).\n\n"
            f"Message: {message}"
        )
        try:
            async with model:
                response = await model.chat(
                    [ConduitMessage(role="user", content=prompt)],
                    ChatOptions(max_tokens=5, temperature=0.0),
                )
            return not response.extract_content().strip().lower().startswith("yes")
        except Exception as e:
            logger.warning("Off-topic LLM classifier failed, failing open: %s", e)
            return False

    @staticmethod
    def _parse_config(raw: dict[str, Any] | None) -> dict[str, Any] | None:
        """Returns a normalised config dict in the new checks-based shape, or None."""
        if not raw:
            return None

        if "checks" in raw:
            return raw

        # Backward-compat: convert the old flat format
        if "prompt_injection" in raw or "off_topic" in raw or "confidence_signal" in raw:
            pi = raw.get("prompt_injection", {})
            ot = raw.get("off_topic", {})
            cs = raw.get("confidence_signal", {})
            return {
                "checks": {
                    "injection": {
                        "enabled": pi.get("enabled", True),
                        "provider": "pattern",
                        "action": pi.get("action", "block"),
                    },
                    "off_topic": {
                        "enabled": ot.get("enabled", False),
                        "provider": "llm",
                        "topics": ot.get("topics", ""),
                    },
                    "confidence": {
                        "enabled": cs.get("enabled", True),
                        "provider": "pattern",
                    },
                },
                "max_input_chars": raw.get("max_input_chars", 4000),
                "max_output_chars": raw.get("max_output_chars", 8000),
            }

        return None


class _FallbackPassProvider:
    """Emergency fallback when no provider is found — always passes."""

    name = "fallback"
    supported_checks: set[str] = set()
    needs_credentials = False

    async def check(self, text: str, check_type: str, config: CheckConfig) -> GuardrailResult:
        return GuardrailResult(passed=True)

    def with_connection(self, conn: Any) -> "_FallbackPassProvider":
        return self
