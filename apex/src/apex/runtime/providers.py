"""Provider policy: allowed providers, keyless providers, test-only guard, API key resolution."""

import os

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


DEFAULT_KEY_ENV_VARS = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "groq": "GROQ_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "azure_openai": "AZURE_OPENAI_API_KEY",
}


def resolve_api_key(
    provider: str,
    *,
    connection_type: str | None = None,
    api_key_env_var: str | None = None,
    auth_type: str | None = None,
    label: str | None = None,
) -> str | None:
    """Resolve a provider API key from the environment; ``None`` for keyless providers.

    Raises:
        ValueError: provider not allowed, no env var configured, or the variable is unset.
    """
    if (auth_type or "").lower() == "none":
        return None
    provider = (provider or "").lower()
    conn_type = (connection_type or "").lower()
    ensure_provider_allowed(provider)

    if is_keyless_provider(provider) or is_keyless_provider(conn_type):
        return os.getenv(api_key_env_var) if api_key_env_var else None

    env_var = api_key_env_var or DEFAULT_KEY_ENV_VARS.get(provider)
    if not env_var:
        raise ValueError("No api_key_env_var configured for connection")
    api_key = os.getenv(env_var)
    if not api_key:
        suffix = f" for connection '{label}'" if label else ""
        raise ValueError(f"{env_var} environment variable not set{suffix}")
    return api_key
