"""LangGraph-backed implementation of ``AgentRuntime``.

A tool-calling graph (model node -> tools node -> loop) over ``langchain-core`` chat
models. LangChain/LangGraph types never leave this module. Provider model
construction is supplied through ``model_factory`` (``langchain_models.build_chat_model``).
"""

from __future__ import annotations

import asyncio
import json
import logging
import operator
import random
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Annotated, Any, TypedDict

import anthropic
import groq
import openai
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langgraph.graph import END, START, StateGraph
from opentelemetry.trace import Tracer

from apex.runtime.contract import (
    ChatMessage,
    CompletionResult,
    ImageBlock,
    ModelClient,
    ModelSpec,
    RunRequest,
    RunResult,
    TextBlock,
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
from apex.interceptors.llm_logging import (
    LlmLogConfig,
    log_llm_error,
    log_llm_request,
    log_llm_response,
)
from apex.runtime.guard import validate_model_spec
from apex.runtime.retry import RetryPolicy, backoff_delay
from apex.runtime.tracing import (
    MODEL_SPAN,
    RUN_SPAN,
    TOOL_SPAN,
    model_attributes,
    noop_tracer,
    record_error,
    run_attributes,
    set_attributes,
    tool_attributes,
    usage_attributes,
)

logger = logging.getLogger(__name__)

ChatModelFactory = Callable[[ModelSpec], BaseChatModel]
Sleep = Callable[[float], Awaitable[None]]

DEFAULT_DEADLINE_SECONDS = 300.0


# --- pure mapping helpers ---------------------------------------------------------


def _to_lc_content(content: Any) -> str | list[str | dict[str, Any]]:
    """Runtime content -> langchain content (standard multimodal blocks)."""
    if isinstance(content, str):
        return content
    blocks: list[str | dict[str, Any]] = []
    for block in content:
        if isinstance(block, TextBlock):
            blocks.append({"type": "text", "text": block.text})
        elif isinstance(block, ImageBlock):
            src = block.source
            kind = "file" if src.media_type == "application/pdf" else "image"
            part: dict[str, Any] = {"type": kind}
            if src.type == "url":
                part["url"] = src.url
            else:
                part["base64"] = src.data
            if src.media_type:
                part["mime_type"] = src.media_type
            blocks.append(part)
    return blocks


def to_lc_message(message: ChatMessage) -> AnyMessage:
    """Runtime message -> langchain-core message."""
    content = _to_lc_content(message.content)
    if message.role == "system":
        return SystemMessage(content=content)
    if message.role == "user":
        return HumanMessage(content=content)
    if message.role == "tool":
        return ToolMessage(
            content=content if isinstance(content, str) else str(content),
            tool_call_id=message.tool_call_id or "",
            name=message.name,
        )
    calls = [
        {"id": tc.id, "name": tc.name, "args": tc.arguments, "type": "tool_call"}
        for tc in message.tool_calls or []
    ]
    return AIMessage(content=content, tool_calls=calls)


def _text_of(content: Any) -> str:
    """Flatten langchain content (str or list of blocks) to plain text."""
    if isinstance(content, str):
        return content
    return "".join(
        b if isinstance(b, str) else str(b.get("text", ""))
        for b in content
        if isinstance(b, str) or b.get("type") == "text"
    )


def from_lc_message(message: AnyMessage) -> ChatMessage:
    """langchain-core message -> runtime message (text-only content)."""
    text = _text_of(message.content)
    if isinstance(message, AIMessage):
        calls = [
            ToolCallRequest(id=tc["id"] or "", name=tc["name"], arguments=tc["args"])
            for tc in message.tool_calls
        ]
        return ChatMessage(role="assistant", content=text, tool_calls=calls or None)
    if isinstance(message, ToolMessage):
        return ChatMessage(
            role="tool", content=text, tool_call_id=message.tool_call_id, name=message.name
        )
    if isinstance(message, SystemMessage):
        return ChatMessage(role="system", content=text)
    return ChatMessage(role="user", content=text)


def to_lc_tool(spec: ToolSpec) -> dict[str, Any]:
    """Runtime tool spec -> OpenAI-format tool dict accepted by ``bind_tools``."""
    return {
        "type": "function",
        "function": {
            "name": spec.name,
            "description": spec.description,
            "parameters": spec.input_schema,
        },
    }


def usage_of(message: AIMessage) -> Usage | None:
    """Usage reported on a model reply, including cache tokens when present."""
    u = message.usage_metadata
    if not u:
        return None
    details: Any = u.get("input_token_details") or {}
    return Usage.of(
        u.get("input_tokens", 0),
        u.get("output_tokens", 0),
        u.get("total_tokens"),
        details.get("cache_read"),
        details.get("cache_creation"),
    )


_CONNECTION_ERRORS = (
    openai.APIConnectionError,
    anthropic.APIConnectionError,
    groq.APIConnectionError,
)
"""SDK connection failures, including ``APITimeoutError`` (a subclass); no status code."""


def _is_timeout(error: BaseException) -> bool:
    return isinstance(error, (TimeoutError, *_CONNECTION_ERRORS))


def _status_code(error: BaseException) -> int | None:
    code = getattr(error, "status_code", None)
    if code is None:
        code = getattr(getattr(error, "response", None), "status_code", None)
    return code if isinstance(code, int) else None


def is_retryable(error: BaseException) -> bool:
    """Retryable provider failures: 429, 5xx and timeouts."""
    if isinstance(error, ProviderError):
        return error.retryable
    if isinstance(error, RuntimeError_):
        return False
    if _is_timeout(error):
        return True
    code = _status_code(error)
    return code is not None and (code == 429 or 500 <= code < 600)


def map_error(error: BaseException) -> BaseException:
    """Provider/asyncio error -> runtime error; unknown errors pass through unchanged."""
    if isinstance(error, RuntimeError_):
        return error
    code = _status_code(error)
    if code is not None or _is_timeout(error):
        headers = getattr(getattr(error, "response", None), "headers", None) or {}
        raw = headers.get("retry-after") if hasattr(headers, "get") else None
        try:
            retry_after = float(raw) if raw is not None else None
        except ValueError:
            retry_after = None
        return ProviderError(
            str(error) or "Model call timed out",
            retryable=is_retryable(error),
            status_code=code,
            retry_after=retry_after,
        )
    return error


def format_tool_result(result: Any) -> str:
    """Tool result -> message content, as the former loop did."""
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        return json.dumps(result)
    return str(result)


# --- retrying model call ------------------------------------------------------------


@dataclass(frozen=True)
class _Caller:
    """Calls a chat model with retry; ``remaining`` bounds retries by the run deadline."""

    model: BaseChatModel
    policy: RetryPolicy
    sleep: Sleep
    options: dict[str, Any]
    remaining: Callable[[], float] | None = None
    log: LlmLogConfig = LlmLogConfig()
    tracer: Tracer = field(default_factory=noop_tracer)
    spec: ModelSpec | None = None

    async def __call__(self, messages: list[AnyMessage]) -> AIMessage:
        """One model call (with its retries) as one ``gen_ai.chat`` span."""
        started = time.monotonic()
        with self.tracer.start_as_current_span(
            MODEL_SPAN, record_exception=False, set_status_on_exception=False
        ) as span:
            if self.spec is not None:
                set_attributes(span, model_attributes(self.spec))
            try:
                reply = await self._call(messages, span)
            except BaseException as e:
                record_error(span, e)
                raise
            finally:
                span.set_attribute("apex.llm.latency_ms", (time.monotonic() - started) * 1000)
            set_attributes(span, usage_attributes(usage_of(reply)))
            return reply

    async def _call(self, messages: list[AnyMessage], span: Any) -> AIMessage:
        debug = self.log.logger.isEnabledFor(self.log.level)
        if debug:
            log_llm_request(self.log, [from_lc_message(m) for m in messages])
        attempt = 1
        while True:
            span.set_attribute("apex.llm.attempts", attempt)
            try:
                reply = await self.model.ainvoke(messages, **self.options)
            except Exception as e:
                if debug and not (is_retryable(e) and attempt < self.policy.max_attempts):
                    log_llm_error(self.log, e)
                if not is_retryable(e) or attempt >= self.policy.max_attempts:
                    raise map_error(e) from e
                delay = backoff_delay(self.policy, attempt, map_error(e), random.random())
                if self.remaining is not None and self.remaining() <= delay:
                    raise map_error(e) from e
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
            if not isinstance(reply, AIMessage):
                raise ProviderError(f"Unexpected model reply: {type(reply).__name__}")
            if debug:
                log_llm_response(self.log, from_lc_message(reply), usage_of(reply))
            return reply


def _options(temperature: float | None, max_tokens: int | None) -> dict[str, Any]:
    return {
        k: v for k, v in {"temperature": temperature, "max_tokens": max_tokens}.items() if v is not None
    }


# --- the graph ----------------------------------------------------------------------


class _State(TypedDict):
    messages: Annotated[list[AnyMessage], operator.add]
    usages: Annotated[list[Usage | None], operator.add]
    iterations: int


async def _run_tool(
    tools: dict[str, ToolSpec], name: str, args: dict[str, Any]
) -> tuple[str, bool]:
    """Run a tool; returns (message content, success)."""
    tool = tools.get(name)
    if tool is None:
        return f"Error: Tool '{name}' not found", False
    try:
        return format_tool_result(await tool.fn(args)), True
    except Exception as e:
        return f"Error executing tool: {e}", False


async def _traced_tool(
    tracer: Tracer, tools: dict[str, ToolSpec], name: str, args: dict[str, Any]
) -> str:
    """``apex.tool`` span: name and success flag only (no arguments, no result)."""
    with tracer.start_as_current_span(TOOL_SPAN) as span:
        content, ok = await _run_tool(tools, name, args)
        set_attributes(span, tool_attributes(name, ok))
        if not ok:
            span.set_attribute("error.type", "ToolError")
        return content


def build_graph(call_model: Callable[[list[AnyMessage]], Awaitable[AIMessage]],
                tools: Sequence[ToolSpec], max_iterations: int,
                tracer: Tracer | None = None) -> Any:
    """Compile model -> tools -> model loop; raises ``MaxIterationsExceeded`` at the cap."""
    by_name = {t.name: t for t in tools}
    tracer = tracer or noop_tracer()

    async def model_node(state: _State) -> dict[str, Any]:
        reply = await call_model(state["messages"])
        return {
            "messages": [reply],
            "usages": [usage_of(reply)],
            "iterations": state["iterations"] + 1,
        }

    async def tools_node(state: _State) -> dict[str, Any]:
        last = state["messages"][-1]
        assert isinstance(last, AIMessage)
        results = [
            ToolMessage(
                content=await _traced_tool(tracer, by_name, tc["name"], tc["args"]),
                tool_call_id=tc["id"] or "",
                name=tc["name"],
            )
            for tc in last.tool_calls
        ]
        return {"messages": results}

    def after_model(state: _State) -> str:
        last = state["messages"][-1]
        return "tools" if isinstance(last, AIMessage) and last.tool_calls else END

    def after_tools(state: _State) -> str:
        if state["iterations"] >= max_iterations:
            raise MaxIterationsExceeded(max_iterations)
        return "model"

    graph = StateGraph(_State)
    graph.add_node("model", model_node)
    graph.add_node("tools", tools_node)
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", after_model, {"tools": "tools", END: END})
    graph.add_conditional_edges("tools", after_tools, {"model": "model"})
    return graph.compile()


# --- the runtime --------------------------------------------------------------------


class _LangGraphClient:
    """``ModelClient`` over one chat model; safe for concurrent calls."""

    def __init__(
        self,
        model: BaseChatModel,
        policy: RetryPolicy,
        sleep: Sleep,
        tracer: Tracer | None = None,
        spec: ModelSpec | None = None,
    ) -> None:
        self._tracer = tracer or noop_tracer()
        self._spec = spec
        self._model = model
        self._policy = policy
        self._sleep = sleep
        self._usages: list[Usage | None] = []

    def usage(self) -> Usage:
        return Usage.aggregate(self._usages)

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> CompletionResult:
        caller = _Caller(
            self._model,
            self._policy,
            self._sleep,
            _options(temperature, max_tokens),
            tracer=self._tracer,
            spec=self._spec,
        )
        reply = await caller([to_lc_message(m) for m in messages])
        usage = usage_of(reply)
        self._usages.append(usage)
        return CompletionResult(text=_text_of(reply.content), usage=usage)


class LangGraphRuntime:
    """``AgentRuntime`` on top of LangGraph and ``langchain-core`` chat models."""

    def __init__(
        self,
        model_factory: ChatModelFactory,
        *,
        retry: RetryPolicy | None = None,
        default_deadline: float = DEFAULT_DEADLINE_SECONDS,
        sleep: Sleep = asyncio.sleep,
        tracer: Tracer | None = None,
    ) -> None:
        self._tracer = tracer or noop_tracer()
        self._model_factory = model_factory
        self._retry = retry or RetryPolicy()
        self._default_deadline = default_deadline
        self._sleep = sleep
        self._scripted: dict[tuple[str, str], BaseChatModel] = {}

    def _model_for(self, spec: ModelSpec) -> BaseChatModel:
        """Build the model; ``mock`` scripts are shared per runtime so one script spans
        the agent loop and nested calls (tools, guardrails) of the same request."""
        if spec.provider.lower() != "mock":
            return self._model_factory(spec)
        key = (spec.model_id, json.dumps(spec.config.get("replies"), sort_keys=True, default=str))
        if key not in self._scripted:
            self._scripted[key] = self._model_factory(spec)
        return self._scripted[key]

    @asynccontextmanager
    async def client(self, spec: ModelSpec) -> AsyncIterator[ModelClient]:
        validate_model_spec(spec)
        yield _LangGraphClient(
            self._model_for(spec), self._retry, self._sleep, self._tracer, spec
        )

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
                with self._tracer.start_as_current_span(
                    RUN_SPAN, record_exception=False, set_status_on_exception=False
                ) as span:
                    try:
                        result = await self._run(request, lambda: ends_at - loop.time())
                    except BaseException as e:
                        record_error(span, e)
                        raise
                    set_attributes(span, run_attributes(result.usage, result.iterations))
                    return result
        except Exception as e:
            if isinstance(e, TimeoutError) and scope.expired():
                raise RuntimeTimeout(f"Agent run exceeded its deadline of {deadline:g}s") from e
            mapped = map_error(e)
            if mapped is e:
                raise
            raise mapped from e

    async def _run(self, request: RunRequest, remaining: Callable[[], float]) -> RunResult:
        validate_model_spec(request.model)
        model = self._model_for(request.model)
        if request.tools:
            bound: Any = model.bind_tools([to_lc_tool(t) for t in request.tools])
        else:
            bound = model
        caller = _Caller(
            bound,
            self._retry,
            self._sleep,
            _options(request.temperature, request.max_tokens),
            remaining,
            tracer=self._tracer,
            spec=request.model,
        )
        graph = build_graph(caller, request.tools, request.max_iterations, self._tracer)
        system: list[AnyMessage] = (
            [SystemMessage(content=request.system_message)] if request.system_message else []
        )
        initial = [to_lc_message(m) for m in request.messages]
        state = await graph.ainvoke(
            {"messages": system + initial, "usages": [], "iterations": 0},
            {"recursion_limit": 2 * request.max_iterations + 5},
        )
        produced: list[AnyMessage] = state["messages"][len(system) + len(initial) :]
        history = [from_lc_message(m) for m in produced]
        results = {m.tool_call_id: m.content for m in history if m.role == "tool"}
        return RunResult(
            text=history[-1].content if isinstance(history[-1].content, str) else "",
            messages=list(request.messages) + history,
            tool_calls=[
                ToolCallRecord(
                    id=tc.id,
                    name=tc.name,
                    arguments=tc.arguments,
                    result=results.get(tc.id),
                )
                for m in history
                for tc in m.tool_calls or []
            ],
            usage=Usage.aggregate(state["usages"]),
            iterations=state["iterations"],
        )
