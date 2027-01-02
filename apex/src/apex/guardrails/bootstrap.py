"""One guardrail provider registration, shared by the API and the job worker."""

from __future__ import annotations

import os
from collections.abc import Mapping

from apex.guardrails.providers.noop import NoopProvider
from apex.guardrails.providers.pattern import PatternProvider
from apex.guardrails.registry import ProviderRegistry

_TRUE = ("1", "true", "yes")


def _enabled(env: Mapping[str, str], name: str) -> bool:
    return env.get(name, "").lower() in _TRUE


def build_guardrail_registry(env: Mapping[str, str] | None = None) -> ProviderRegistry:
    """Pattern and no-op providers, plus Lakera / Perspective when enabled by env."""
    env = os.environ if env is None else env
    registry = ProviderRegistry()
    registry.register(PatternProvider())
    registry.register(NoopProvider())
    if _enabled(env, "LAKERA_ENABLED"):
        from apex.guardrails.providers.lakera import LakeraProvider

        registry.register(LakeraProvider())
    if _enabled(env, "PERSPECTIVE_ENABLED"):
        from apex.guardrails.providers.perspective import PerspectiveProvider

        registry.register(PerspectiveProvider())
    return registry
