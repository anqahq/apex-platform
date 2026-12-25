"""Shared factory for instantiating conduit chat models from provider primitives."""

from typing import Any

from conduit.core.protocols import ChatModel
from conduit.providers.anthropic import AnthropicModel
from conduit.providers.azure_openai import AzureOpenAIModel
from conduit.providers.groq import GroqModel
from conduit.providers.openai import OpenAIModel
from conduit.providers.mock import MockModel
from conduit.providers.openai_compatible import OpenAICompatibleModel
from conduit.schema.responses import FunctionCall, Response, ToolCall, Usage

from apex.core.config import settings

TEST_ENVIRONMENT = "test"


class ScriptedModel(MockModel):
    """MockModel usable as an async context manager, like the real providers."""

    async def __aenter__(self) -> "ScriptedModel":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None


def _scripted_response(index: int, reply: str | dict[str, Any]) -> Response:
    """Build a Response from a scripted reply: plain text, or {"tool_call": {...}, "text": ...}."""
    usage = Usage(input_tokens=10, output_tokens=5, total_tokens=15)
    if isinstance(reply, str):
        return Response(content=reply, stop_reason="end_turn", usage=usage)
    call = reply["tool_call"]
    return Response(
        content=reply.get("text", ""),
        stop_reason="tool_use",
        usage=usage,
        tool_calls=[
            ToolCall(
                id=call.get("id", f"call_{index}"),
                function=FunctionCall(name=call["name"], arguments=call.get("arguments", {})),
            )
        ],
    )


def create_scripted_model(model_id: str, config: dict[str, Any] | None) -> ScriptedModel:
    """Build a MockModel replaying config["replies"] in order (cycled)."""
    replies = (config or {}).get("replies") or ["Mock response"]
    return ScriptedModel(
        responses=[_scripted_response(i, r) for i, r in enumerate(replies)], model=model_id
    )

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


def create_conduit_model(
    provider: str,
    model_id: str,
    api_key: str | None,
    base_url: str | None = None,
    api_version: str | None = None,
    config: dict[str, Any] | None = None,
    environment: str | None = None,
) -> ChatModel:
    """Instantiate the correct conduit ChatModel from provider primitives.

    Args:
        provider: Provider name (openai, anthropic, groq, azure_openai, openai_compatible, ollama)
        model_id: Model identifier / deployment name
        api_key: API key, or None for keyless providers
        base_url: Override base URL (required for openai_compatible / azure_openai)
        api_version: Azure API version (azure_openai only)
        config: ModelRef config; for the test-only ``mock`` provider, ``replies`` is the script
        environment: Override of settings.environment (``mock`` requires "test")

    Returns:
        A conduit ChatModel ready to use as a context manager.

    Raises:
        ValueError: If required fields are missing or the provider is unsupported.
    """
    if not provider:
        raise ValueError("provider is required")
    provider = provider.lower()
    ensure_provider_allowed(provider, environment)
    base_url = (base_url or "").strip() or None

    if provider == "mock":
        return create_scripted_model(model_id, config)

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
