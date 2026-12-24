"""Provider registry — singleton loaded at startup and stored on app.state."""

from __future__ import annotations

from apex.guardrails.base import GuardrailProvider


class ProviderRegistry:
    def __init__(self) -> None:
        self._providers: dict[str, GuardrailProvider] = {}

    def register(self, provider: GuardrailProvider) -> None:
        self._providers[provider.name] = provider

    def get(self, name: str) -> GuardrailProvider | None:
        return self._providers.get(name)

    def get_for_check(self, check_type: str) -> list[GuardrailProvider]:
        return [p for p in self._providers.values() if check_type in p.supported_checks]

    def list_all(self) -> list[dict]:
        return [
            {
                "name": p.name,
                "supported_checks": sorted(p.supported_checks),
                "needs_credentials": p.needs_credentials,
            }
            for p in self._providers.values()
        ]
