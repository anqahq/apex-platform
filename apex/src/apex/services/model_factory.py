"""Shared factory for instantiating conduit chat models from provider primitives."""

from conduit.core.protocols import ChatModel
from conduit.providers.anthropic import AnthropicModel
from conduit.providers.azure_openai import AzureOpenAIModel
from conduit.providers.groq import GroqModel
from conduit.providers.openai import OpenAIModel
from conduit.providers.openai_compatible import OpenAICompatibleModel

# Providers that do not require an API key by default (self-hosted, local)
KEYLESS_PROVIDERS = {"openai_compatible", "ollama"}


def create_conduit_model(
    provider: str,
    model_id: str,
    api_key: str | None,
    base_url: str | None = None,
    api_version: str | None = None,
) -> ChatModel:
    """Instantiate the correct conduit ChatModel from provider primitives.

    Args:
        provider: Provider name (openai, anthropic, groq, azure_openai, openai_compatible, ollama)
        model_id: Model identifier / deployment name
        api_key: API key, or None for keyless providers
        base_url: Override base URL (required for openai_compatible / azure_openai)
        api_version: Azure API version (azure_openai only)

    Returns:
        A conduit ChatModel ready to use as a context manager.

    Raises:
        ValueError: If required fields are missing or the provider is unsupported.
    """
    if not provider:
        raise ValueError("provider is required")
    provider = provider.lower()
    base_url = (base_url or "").strip() or None

    if provider in ("openai_compatible", "ollama"):
        url = base_url or ("http://localhost:11434/v1" if provider == "ollama" else None)
        if not url:
            raise ValueError("base_url is required for openai_compatible provider")
        return OpenAICompatibleModel(api_key=api_key, model=model_id, base_url=url)

    if provider == "azure_openai":
        if not base_url:
            raise ValueError("base_url (Azure endpoint) is required for azure_openai")
        if not api_key:
            raise ValueError("API key must be set for azure_openai")
        return AzureOpenAIModel(
            api_key=api_key,
            model=model_id,
            azure_endpoint=base_url,
            api_version=api_version or "2024-02-01",
        )

    if provider == "openai":
        if not api_key:
            raise ValueError("API key must be set for openai")
        return OpenAIModel(
            api_key=api_key,
            model=model_id,
            base_url=base_url or "https://api.openai.com/v1",
        )

    if provider == "anthropic":
        if not api_key:
            raise ValueError("API key must be set for anthropic")
        return AnthropicModel(
            api_key=api_key,
            model=model_id,
            base_url=base_url or "https://api.anthropic.com/v1",
        )

    if provider == "groq":
        if not api_key:
            raise ValueError("API key must be set for groq")
        return GroqModel(
            api_key=api_key,
            model=model_id,
            base_url=base_url or "https://api.groq.com/openai/v1",
        )

    raise ValueError(f"Unsupported provider: {provider}")
