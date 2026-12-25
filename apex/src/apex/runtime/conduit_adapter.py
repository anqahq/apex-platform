"""Conduit-backed implementation of ``AgentRuntime``.

Temporary: removed once the LangGraph runtime passes the same contract tests.
Conduit types never leave this module.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from conduit.agent.loop import tool_loop
from conduit.core.protocols import ChatModel
from conduit.providers.anthropic import AnthropicModel
from conduit.providers.azure_openai import AzureOpenAIModel
from conduit.providers.groq import GroqModel
from conduit.providers.mock import MockModel
from conduit.providers.openai import OpenAIModel
from conduit.providers.openai_compatible import OpenAICompatibleModel
from conduit.errors import (
    MaxIterationsError,
    RateLimitError,
)
from conduit.errors import ProviderError as ConduitProviderError
from conduit.errors import TimeoutError as ConduitTimeoutError
from conduit.interceptors.base import Interceptor
from conduit.schema.messages import Message as ConduitMessage
from conduit.schema.options import ChatOptions
from conduit.schema.responses import FunctionCall as ConduitFunctionCall
from conduit.schema.responses import Response as ConduitResponse
from conduit.schema.responses import ToolCall as ConduitToolCall
from conduit.schema.responses import Usage as ConduitUsage
from conduit.tools import Tool as ConduitTool
from pydantic import BaseModel, ConfigDict

from apex.interceptors.llm_logging import (
    LlmLogConfig,
    log_llm_error,
    log_llm_request,
    log_llm_response,
)
from apex.runtime.contract import (
    ChatMessage,
    CompletionResult,
    ModelClient,
    ModelSpec,
    RunRequest,
    RunResult,
    ToolCallRecord,
    ToolCallRequest,
    ToolSpec,
    Usage,
)
from apex.runtime.errors import (
    MaxIterationsExceeded,
    ProviderError,
    RuntimeError_,
    RuntimeTimeout,
)
from apex.runtime.guard import validate_model_spec
from apex.services.model_factory import ensure_provider_allowed

logger = logging.getLogger(__name__)

ModelFactory = Callable[[ModelSpec], ChatModel]
Sleep = Callable[[float], Awaitable[None]]


@dataclass(frozen=True)
class RetryPolicy:
    """Bounded exponential backoff: ``max_attempts`` counts the first try."""

    max_attempts: int = 3
    initial_delay: float = 0.5
    multiplier: float = 2.0
    max_delay: float = 8.0
    jitter: float = 0.1


DEFAULT_DEADLINE_SECONDS = 300.0


# --- model construction -----------------------------------------------------------


class ScriptedModel(MockModel):
    """MockModel usable as an async context manager, like the real providers."""

    async def __aenter__(self) -> "ScriptedModel":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None


def _scripted_response(index: int, reply: str | dict[str, Any]) -> ConduitResponse:
    """Build a Response from a scripted reply: plain text, or {"tool_call": {...}, "text": ...}."""
    usage = ConduitUsage(input_tokens=10, output_tokens=5, total_tokens=15)
    if isinstance(reply, str):
        return ConduitResponse(content=reply, stop_reason="end_turn", usage=usage)
    call = reply["tool_call"]
    return ConduitResponse(
        content=reply.get("text", ""),
        stop_reason="tool_use",
        usage=usage,
        tool_calls=[
            ConduitToolCall(
                id=call.get("id", f"call_{index}"),
                function=ConduitFunctionCall(name=call["name"], arguments=call.get("arguments", {})),
            )
        ],
    )


def create_scripted_model(model_id: str, config: dict[str, Any] | None) -> ScriptedModel:
    """Build a MockModel replaying config["replies"] in order (cycled)."""
    replies = (config or {}).get("replies") or ["Mock response"]
    return ScriptedModel(
        responses=[_scripted_response(i, r) for i, r in enumerate(replies)], model=model_id
    )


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


# --- pure mapping helpers ---------------------------------------------------------


def model_from_spec(spec: ModelSpec) -> ChatModel:
    """Default model factory: ``ModelSpec`` -> Conduit model."""
    return create_conduit_model(
        provider=spec.provider,
        model_id=spec.model_id,
        api_key=spec.api_key,
        base_url=spec.base_url,
        api_version=spec.api_version,
        config=spec.config,
        environment=spec.environment,
    )


def to_conduit_message(message: ChatMessage) -> ConduitMessage:
    """Runtime message -> Conduit message."""
    content: Any = (
        message.content
        if isinstance(message.content, str)
        else [b.model_dump(exclude_none=True) for b in message.content]
    )
    tool_calls = (
        [
            ConduitToolCall(
                id=tc.id, function=ConduitFunctionCall(name=tc.name, arguments=tc.arguments)
            )
            for tc in message.tool_calls
        ]
        if message.tool_calls
        else None
    )
    return ConduitMessage(
        role=message.role,
        content=content,
        name=message.name,
        tool_call_id=message.tool_call_id,
        tool_calls=tool_calls,
    )


def from_conduit_message(message: ConduitMessage) -> ChatMessage:
    """Conduit message -> runtime message."""
    content: Any = (
        message.content
        if isinstance(message.content, str)
        else [
            {"type": "text", "text": b} if isinstance(b, str) else b.model_dump(exclude_none=True)
            for b in message.content
        ]
    )
    calls = (
        [
            ToolCallRequest(id=tc.id, name=tc.function.name, arguments=tc.function.arguments)
            for tc in message.tool_calls
        ]
        if message.tool_calls
        else None
    )
    return ChatMessage(
        role=message.role,
        content=content,
        name=message.name,
        tool_call_id=message.tool_call_id,
        tool_calls=calls,
    )


def response_message(response: ConduitResponse) -> ChatMessage:
    """Conduit response -> runtime assistant message."""
    calls = (
        [
            ToolCallRequest(id=tc.id, name=tc.function.name, arguments=tc.function.arguments)
            for tc in response.tool_calls
        ]
        if response.tool_calls
        else None
    )
    return ChatMessage(role="assistant", content=response.extract_content(), tool_calls=calls)


def from_conduit_usage(response: ConduitResponse) -> Usage:
    """Conduit response usage -> runtime usage (total defaults to input + output)."""
    u = response.usage
    return Usage.of(
        u.input_tokens,
        u.output_tokens,
        u.total_tokens,
        u.cache_read_tokens,
        u.cache_creation_tokens,
    )


class _AnyArguments(BaseModel):
    model_config = ConfigDict(extra="allow")


class _SpecTool(ConduitTool):
    """Conduit tool backed by a ``ToolSpec``: arguments pass through unvalidated."""

    spec: ToolSpec

    def to_json_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.spec.name,
                "description": self.spec.description,
                "parameters": self.spec.input_schema,
            },
        }

    async def execute(self, arguments: dict[str, Any]) -> Any:
        return await self.spec.fn(arguments)


def to_conduit_tool(spec: ToolSpec) -> ConduitTool:
    """Runtime tool spec -> Conduit tool. ``spec.fn`` is awaited with the arguments dict."""
    return _SpecTool(
        name=spec.name,
        description=spec.description,
        parameters=_AnyArguments,
        fn=lambda _params: None,
        spec=spec,
    )


def is_retryable(error: BaseException) -> bool:
    """Retryable provider failures: 429, 5xx and timeouts."""
    if isinstance(error, RateLimitError | ConduitTimeoutError | asyncio.TimeoutError):
        return True
    if isinstance(error, ConduitProviderError) and error.status_code is not None:
        return 500 <= error.status_code < 600
    return False


def map_error(error: BaseException, *, max_iterations: int = 0) -> BaseException:
    """Conduit/asyncio error -> runtime error; unknown errors pass through unchanged."""
    if isinstance(error, RuntimeError_):
        return error
    if isinstance(error, MaxIterationsError):
        return MaxIterationsExceeded(max_iterations)
    if isinstance(error, ConduitTimeoutError):
        return RuntimeTimeout(str(error) or "Model call timed out")
    if isinstance(error, TimeoutError):
        return ProviderError(str(error) or "Model call timed out", retryable=True)
    if isinstance(error, ConduitProviderError):
        retry_after = getattr(error, "retry_after", None)
        return ProviderError(
            str(error),
            retryable=is_retryable(error),
            status_code=error.status_code,
            retry_after=float(retry_after) if isinstance(retry_after, int | float) else None,
        )
    return error


def backoff_delay(policy: RetryPolicy, attempt: int, error: BaseException, rand: float) -> float:
    """Delay before retry number ``attempt`` (1-based); honours ``Retry-After`` for 429s.

    ``rand`` in [0, 1) is injected to keep this pure.
    """
    delay = min(policy.initial_delay * policy.multiplier ** (attempt - 1), policy.max_delay)
    delay += delay * policy.jitter * (2 * rand - 1)
    retry_after = getattr(error, "retry_after", None)
    if isinstance(retry_after, int | float):
        delay = max(delay, min(float(retry_after), policy.max_delay))
    return max(0.0, delay)


# --- retry + usage wrapper around one model --------------------------------------


@dataclass
class _MeteredModel:
    """ChatModel wrapper: retries retryable failures and records usage of each success."""

    inner: ChatModel
    policy: RetryPolicy
    sleep: Sleep
    log: LlmLogConfig = field(default_factory=LlmLogConfig)
    usages: list[Usage] = field(default_factory=list)
    remaining: Callable[[], float] | None = None

    async def chat(
        self, messages: list[ConduitMessage], options: ChatOptions | None = None
    ) -> ConduitResponse:
        attempt = 1
        log_llm_request(self.log, [from_conduit_message(m) for m in messages])
        while True:
            try:
                response = await self.inner.chat(messages, options)
            except Exception as e:
                if not is_retryable(e) or attempt >= self.policy.max_attempts:
                    log_llm_error(self.log, e)
                    raise
                delay = backoff_delay(self.policy, attempt, e, random.random())
                if self.remaining is not None and self.remaining() <= delay:
                    log_llm_error(self.log, e)
                    raise
                logger.warning(
                    "Retrying model call (attempt %d/%d) in %.2fs: %s",
                    attempt + 1,
                    self.policy.max_attempts,
                    delay,
                    e,
                )
                await self.sleep(delay)
                attempt += 1
                continue
            usage = from_conduit_usage(response)
            self.usages.append(usage)
            log_llm_response(self.log, response_message(response), usage)
            return response


class _ConduitClient:
    """``ModelClient`` over one open Conduit model; safe for concurrent calls."""

    def __init__(self, model: _MeteredModel) -> None:
        self._model = model

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> CompletionResult:
        opts = ChatOptions(temperature=temperature, max_tokens=max_tokens)
        try:
            response = await self._model.chat([to_conduit_message(m) for m in messages], opts)
        except Exception as e:
            mapped = map_error(e)
            if mapped is e:
                raise
            raise mapped from e
        return CompletionResult(
            text=response.extract_content(), usage=from_conduit_usage(response)
        )


# --- the runtime ------------------------------------------------------------------


class ConduitRuntime:
    """``AgentRuntime`` on top of Conduit's ``tool_loop``."""

    def __init__(
        self,
        model_factory: ModelFactory = model_from_spec,
        *,
        retry: RetryPolicy | None = None,
        default_deadline: float = DEFAULT_DEADLINE_SECONDS,
        interceptors: list[Interceptor] | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._model_factory = model_factory
        self._retry = retry or RetryPolicy()
        self._default_deadline = default_deadline
        self._interceptors: list[Interceptor] = interceptors or []
        self._scripted: dict[tuple[str, str], ChatModel] = {}
        self._sleep = sleep

    def _model_for(self, spec: ModelSpec) -> ChatModel:
        """Build the model; ``mock`` scripts are shared per runtime so one script spans
        the agent loop and nested calls (tools, guardrails) of the same request."""
        if spec.provider.lower() != "mock":
            return self._model_factory(spec)
        key = (spec.model_id, json.dumps(spec.config.get("replies"), sort_keys=True, default=str))
        if key not in self._scripted:
            self._scripted[key] = self._model_factory(spec)
        return self._scripted[key]

    @asynccontextmanager
    async def _open(self, spec: ModelSpec) -> AsyncIterator[ChatModel]:
        validate_model_spec(spec)
        model = self._model_for(spec)
        async with AsyncExitStack() as stack:
            if hasattr(model, "__aenter__"):
                await stack.enter_async_context(model)  # type: ignore[arg-type]
            yield model

    @asynccontextmanager
    async def client(self, spec: ModelSpec) -> AsyncIterator[ModelClient]:
        async with self._open(spec) as model:
            yield _ConduitClient(_MeteredModel(model, self._retry, self._sleep))

    async def complete(
        self,
        spec: ModelSpec,
        messages: Sequence[ChatMessage],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> CompletionResult:
        async with self.client(spec) as client:
            return await client.complete(
                messages, temperature=temperature, max_tokens=max_tokens
            )

    async def run(self, request: RunRequest) -> RunResult:
        deadline = request.deadline if request.deadline is not None else self._default_deadline
        loop = asyncio.get_running_loop()
        ends_at = loop.time() + deadline
        scope = asyncio.timeout(deadline)
        try:
            async with scope:
                return await self._run(request, lambda: ends_at - loop.time())
        except Exception as e:
            if isinstance(e, TimeoutError) and scope.expired():
                raise RuntimeTimeout(f"Agent run exceeded its deadline of {deadline:g}s") from e
            mapped = map_error(e, max_iterations=request.max_iterations)
            if mapped is e:
                raise
            raise mapped from e

    async def _run(self, request: RunRequest, remaining: Callable[[], float]) -> RunResult:
        opts = ChatOptions(temperature=request.temperature, max_tokens=request.max_tokens)
        system = (
            [ConduitMessage(role="system", content=request.system_message)]
            if request.system_message
            else []
        )
        messages = system + [to_conduit_message(m) for m in request.messages]
        async with self._open(request.model) as model:
            metered = _MeteredModel(model, self._retry, self._sleep, remaining=remaining)
            result = await tool_loop(
                metered,  # type: ignore[arg-type]
                messages,
                tools=[to_conduit_tool(t) for t in request.tools],
                max_iterations=request.max_iterations,
                chat_opts=opts,
                interceptors=self._interceptors or None,
            )
        tool_results = {
            m.tool_call_id: m.content if isinstance(m.content, str) else str(m.content)
            for m in result.messages
            if m.role == "tool" and m.tool_call_id
        }
        return RunResult(
            text=result.response.extract_content(),
            messages=[from_conduit_message(m) for m in result.messages[len(system) :]],
            tool_calls=[
                ToolCallRecord(
                    id=tc.id,
                    name=tc.function.name,
                    arguments=tc.function.arguments,
                    result=tool_results.get(tc.id),
                )
                for tc in result.tool_calls_made
            ],
            usage=Usage.aggregate(metered.usages),
            iterations=result.iterations,
        )
