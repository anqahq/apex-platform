"""PerspectiveProvider — toxicity via Google Perspective API.

Requires a Connection with connection_type="guardrail", provider="perspective",
and api_key_env_var pointing to a valid Perspective API key env var.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

from apex.guardrails.base import CheckConfig, GuardrailResult

logger = logging.getLogger(__name__)

_PERSPECTIVE_URL = (
    "https://commentanalyzer.googleapis.com/v1alpha1/comments:analyze"
)


class PerspectiveProvider:
    name = "perspective"
    supported_checks: set[str] = {"toxicity"}
    needs_credentials = True

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key

    def with_connection(self, conn: Any) -> "PerspectiveProvider":
        env_var = getattr(conn, "api_key_env_var", None)
        api_key = os.getenv(env_var) if env_var else None
        return PerspectiveProvider(api_key=api_key)

    async def check(self, text: str, check_type: str, config: CheckConfig) -> GuardrailResult:
        if not self._api_key:
            logger.warning("PerspectiveProvider: no API key configured, skipping check")
            return GuardrailResult(passed=True)

        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.post(
                    _PERSPECTIVE_URL,
                    params={"key": self._api_key},
                    json={
                        "comment": {"text": text},
                        "requestedAttributes": {"TOXICITY": {}},
                    },
                )
                response.raise_for_status()
                data = response.json()
        except Exception as e:
            logger.warning("PerspectiveProvider request failed, failing open: %s", e)
            return GuardrailResult(passed=True)

        score = (
            data.get("attributeScores", {})
            .get("TOXICITY", {})
            .get("summaryScore", {})
            .get("value", 0.0)
        )

        if score >= config.threshold and config.action == "block":
            return GuardrailResult(
                passed=False,
                reason="Your message was flagged for potentially toxic content.",
            )

        return GuardrailResult(passed=True)
