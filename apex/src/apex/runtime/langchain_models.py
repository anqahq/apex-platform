"""``ModelSpec`` -> ``langchain-core`` chat model, for the LangGraph runtime."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import count
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field, SecretStr

from apex.runtime.contract import ModelSpec
from apex.core.config import settings
from apex.runtime.guard import validate_model_spec

DEFAULT_OLLAMA_URL = "http://localhost:11434/v1"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_BASE_URLS = {"ollama": DEFAULT_OLLAMA_URL, "openrouter": OPENROUTER_BASE_URL}
DEFAULT_AZURE_API_VERSION = "2024-02-01"
KEYLESS_PLACEHOLDER = "not-needed"


def _sdk_options() -> dict[str, Any]:
    """Our runtime owns retry and deadlines: no SDK retry, and a bounded request timeout."""
    return {"max_retries": 0, "timeout": settings.provider_request_timeout_seconds}



def scripted_reply(index: int, reply: str | dict[str, Any]) -> AIMessage:
    """One scripted reply: plain text, or ``{"tool_call": {...}, "text"?: ...}``.

    Reports 10 input / 5 output / 15 total tokens, like the former mock provider.
    """
    usage = {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}
    if isinstance(reply, str):
        return AIMessage(content=reply, usage_metadata=usage)  # type: ignore[arg-type]
    call = reply["tool_call"]
    return AIMessage(
        content=reply.get("text", ""),
        tool_calls=[
            {
                "id": call.get("id", f"call_{index}"),
                "name": call["name"],
                "args": call.get("arguments", {}),
                "type": "tool_call",
            }
        ],
        usage_metadata=usage,  # type: ignore[arg-type]
    )


class ScriptedChatModel(BaseChatModel):
    """Test-only chat model replaying ``replies`` in order, cycling, one per model call."""

    replies: list[str | dict[str, Any]] = Field(
        default_factory=lambda: list[str | dict[str, Any]](["Mock response"])
    )
    _calls: Any = None

    def model_post_init(self, __context: Any) -> None:
        self._calls = count()

    @property
    def _llm_type(self) -> str:
        return "apex-scripted"

    def _next(self) -> ChatResult:
        n = next(self._calls)
        i = n % len(self.replies)
        return ChatResult(generations=[ChatGeneration(message=scripted_reply(i, self.replies[i]))])

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        return self._next()

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        return self._next()

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> ScriptedChatModel:
        return self


def _required_key(spec: ModelSpec) -> SecretStr:
    if not spec.api_key:
        raise ValueError(f"API key must be set for {spec.provider.lower()}")
    return SecretStr(spec.api_key)


def build_chat_model(spec: ModelSpec) -> BaseChatModel:
    """Build the chat model for ``spec`` (no network access at construction).

    Raises:
        ValueError: missing provider/key/base URL, or an unsupported provider.
    """
    validate_model_spec(spec)
    provider = spec.provider.lower()
    base_url = (spec.base_url or "").strip() or None

    if provider == "mock":
        replies = spec.config.get("replies") or ["Mock response"]
        return ScriptedChatModel(replies=list(replies))

    if provider in ("openai_compatible", "ollama", "openrouter"):
        from langchain_openai import ChatOpenAI

        url = base_url or DEFAULT_BASE_URLS.get(provider)
        if not url:
            raise ValueError("base_url is required for openai_compatible provider")
        api_key = _required_key(spec) if provider == "openrouter" else SecretStr(
            spec.api_key or KEYLESS_PLACEHOLDER
        )
        return ChatOpenAI(
            model=spec.model_id,
            api_key=api_key,
            base_url=url,
            **_sdk_options(),
        )

    if provider == "azure_openai":
        from langchain_openai import AzureChatOpenAI

        if not base_url:
            raise ValueError("base_url (Azure endpoint) is required for azure_openai")
        return AzureChatOpenAI(
            azure_deployment=spec.model_id,
            azure_endpoint=base_url,
            api_version=spec.api_version or DEFAULT_AZURE_API_VERSION,
            api_key=_required_key(spec),
            **_sdk_options(),
        )

    if provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=spec.model_id, api_key=_required_key(spec), base_url=base_url, **_sdk_options()
        )

    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(  # type: ignore[call-arg]
            model=spec.model_id,
            api_key=_required_key(spec),
            base_url=base_url,
            **_sdk_options(),
        )

    if provider == "groq":
        from langchain_groq import ChatGroq

        return ChatGroq(  # type: ignore[call-arg]
            model=spec.model_id,
            api_key=_required_key(spec),
            base_url=base_url,
            **_sdk_options(),
        )

    raise ValueError(f"Unsupported provider: {provider}")
