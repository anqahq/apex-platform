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

# Provider default endpoints: the only hosts a server environment key may be sent to.
DEFAULT_PROVIDER_URLS = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com",
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
}
AZURE_ENDPOINT_ENV_VAR = "AZURE_OPENAI_ENDPOINT"

ENV_VAR_UNAVAILABLE = "This environment variable is not available for connections"
ENV_KEY_CUSTOM_URL = (
    "Server environment keys can only be used with the provider's default URL. "
    "Paste an API key for this connection instead."
)

_DENIED_EXACT = frozenset({"SECRET_KEY", "APEX_ENCRYPTION_KEY", "DATABASE_URL", "REDIS_URL"})
_DENIED_PREFIXES = ("POSTGRES_", "LANGFUSE_", "APEX_BOOTSTRAP_")
_DENIED_FRAGMENTS = ("PASSWORD", "SECRET")


def parse_env_var_list(raw: str | None) -> frozenset[str]:
    return frozenset(p.strip() for p in (raw or "").split(",") if p.strip())


def is_denied_env_var(name: str, allowlist: frozenset[str] = frozenset()) -> bool:
    """Hard deny: server secrets are never usable as provider keys, whatever the config."""
    upper = name.upper()
    if upper in _DENIED_EXACT or upper.startswith(_DENIED_PREFIXES):
        return True
    explicitly_allowed_key = name in allowlist and upper.endswith("_API_KEY")
    return any(f in upper for f in _DENIED_FRAGMENTS) and not explicitly_allowed_key


def env_var_usable(name: str, allowlist: frozenset[str]) -> bool:
    return name in allowlist and not is_denied_env_var(name, allowlist)


def validate_env_var_name(name: str, allowlist: frozenset[str] | None = None) -> None:
    """Raise ValueError (uniform message) unless ``name`` may back a connection."""
    allowed = parse_env_var_list(settings.apex_shared_key_env_vars) if allowlist is None else allowlist
    if not env_var_usable(name, allowed):
        raise ValueError(ENV_VAR_UNAVAILABLE)


def _norm_url(url: str) -> str:
    return url.strip().rstrip("/").lower()


def env_key_url_allowed(
    provider: str, base_url: str | None, operator_azure_endpoint: str | None
) -> bool:
    """A server env key may only go to the provider's default URL (azure: operator's endpoint)."""
    url = _norm_url(base_url or "")
    if provider == "azure_openai":
        endpoint = _norm_url(operator_azure_endpoint or "")
        return bool(endpoint) and url == endpoint
    default = DEFAULT_PROVIDER_URLS.get(provider)
    return not url or (default is not None and url == _norm_url(default))


def env_key_name(
    provider: str,
    connection_type: str | None,
    api_key_env_var: str | None,
    base_url: str | None,
    allowlist: frozenset[str] | None = None,
) -> str | None:
    """Policy check for an env-var key; returns the variable to read (``None``: keyless).

    Raises:
        ValueError: variable not available (uniform message) or URL is not the default.
    """
    provider = (provider or "").lower()
    keyless = is_keyless_provider(provider) or is_keyless_provider((connection_type or "").lower())
    if keyless and not api_key_env_var:
        return None
    env_var = (api_key_env_var or "").strip() or DEFAULT_KEY_ENV_VARS.get(provider)
    if not env_var:
        raise ValueError("No api_key_env_var configured for connection")
    validate_env_var_name(env_var, allowlist)
    azure_endpoint = os.getenv(AZURE_ENDPOINT_ENV_VAR) if provider == "azure_openai" else None
    custom_url = bool((base_url or "").strip())
    if not env_key_url_allowed(provider, base_url, azure_endpoint) or (keyless and custom_url):
        raise ValueError(ENV_KEY_CUSTOM_URL)
    return env_var


def resolve_api_key(
    provider: str,
    *,
    connection_type: str | None = None,
    api_key_env_var: str | None = None,
    auth_type: str | None = None,
    label: str | None = None,
    base_url: str | None = None,
    allowlist: frozenset[str] | None = None,
) -> str | None:
    """Resolve a provider API key from the environment; ``None`` for keyless providers.

    Only variables in ``APEX_SHARED_KEY_ENV_VARS`` (and not hard-denied) are readable, and
    only for the provider's default URL. Anything else fails closed with a uniform message.

    Raises:
        ValueError: provider not allowed, variable not available, URL not the default.
    """
    if (auth_type or "").lower() == "none":
        return None
    ensure_provider_allowed((provider or "").lower())
    env_var = env_key_name(provider, connection_type, api_key_env_var, base_url, allowlist)
    if env_var is None:
        return None
    api_key = os.getenv(env_var)
    if not api_key:
        raise ValueError(ENV_VAR_UNAVAILABLE)
    return api_key
