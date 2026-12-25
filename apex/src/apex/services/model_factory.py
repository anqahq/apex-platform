"""Apex-level provider policy: which providers are allowed and which need no API key."""

from apex.core.config import settings

TEST_ENVIRONMENT = "test"


# Providers that do not require an API key by default (self-hosted, local)
KEYLESS_PROVIDERS = {"openai_compatible", "ollama"}
TEST_ONLY_PROVIDERS = {"mock"}


def _effective_environment(environment: str | None) -> str:
    return environment if environment is not None else settings.environment


def ensure_provider_allowed(provider: str, environment: str | None = None) -> None:
    """Reject test-only providers (``mock``) outside the test environment."""
    if (
        provider.lower() in TEST_ONLY_PROVIDERS
        and _effective_environment(environment) != TEST_ENVIRONMENT
    ):
        raise ValueError(f"Unsupported provider: {provider.lower()}")


def is_keyless_provider(provider: str, environment: str | None = None) -> bool:
    """True if the provider needs no API key (``mock`` only in the test environment)."""
    provider = provider.lower()
    if provider in TEST_ONLY_PROVIDERS:
        return _effective_environment(environment) == TEST_ENVIRONMENT
    return provider in KEYLESS_PROVIDERS
