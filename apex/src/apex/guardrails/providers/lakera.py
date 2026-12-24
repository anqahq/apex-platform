"""LakeraProvider — enterprise injection + toxicity via Lakera Guard API.

Requires a Connection with connection_type="guardrail", provider="lakera",
and api_key_env_var pointing to a valid Lakera API key env var.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

from apex.guardrails.base import CheckConfig, GuardrailResult

logger = logging.getLogger(__name__)

_LAKERA_URL = "https://api.lakera.ai/v2/guard"


class LakeraProvider:
    name = "lakera"
    supported_checks: set[str] = {"injection", "toxicity"}
    needs_credentials = True

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key

    def with_connection(self, conn: Any) -> "LakeraProvider":
        env_var = getattr(conn, "api_key_env_var", None)
        api_key = os.getenv(env_var) if env_var else None
        return LakeraProvider(api_key=api_key)

    async def check(self, text: str, check_type: str, config: CheckConfig) -> GuardrailResult:
        if not self._api_key:
            logger.warning("LakeraProvider: no API key configured, skipping check")
            return GuardrailResult(passed=True)

        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.post(
                    _LAKERA_URL,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json={"input": [{"role": "user", "content": text}]},
                )
                response.raise_for_status()
                data = response.json()
        except Exception as e:
            logger.warning("LakeraProvider request failed, failing open: %s", e)
            return GuardrailResult(passed=True)

        results = data.get("results", [])
        flagged = results[0].get("flagged", False) if results else False

        if flagged and config.action == "block":
            return GuardrailResult(
                passed=False,
                reason="Your message was flagged by the content safety filter.",
            )

        return GuardrailResult(passed=True)
