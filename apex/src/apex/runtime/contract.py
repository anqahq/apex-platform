"""Apex-owned AgentRuntime contract.

Pure types and protocols: no LangChain imports belong in this module.
Adapters translate between these types and a concrete LLM library.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, AsyncContextManager, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

Role = Literal["system", "user", "assistant", "tool"]


class TextBlock(BaseModel):
    """Text part of multimodal content."""

    type: Literal["text"] = "text"
    text: str


class ImageSource(BaseModel):
    """Image (or PDF) payload: a URL or base64 data."""

    type: Literal["url", "base64"]
    url: str | None = None
    data: str | None = None
    media_type: str | None = None


class ImageBlock(BaseModel):
    """Image part of multimodal content."""

    type: Literal["image"] = "image"
    source: ImageSource


ContentBlock = TextBlock | ImageBlock
MessageContent = str | list[ContentBlock]


class ToolCallRequest(BaseModel):
    """A tool invocation requested by the model, as stored on assistant messages."""

    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ChatMessage(BaseModel):
    """One conversation message; round-trips through ``to_stored``/``from_stored``.

    The stored form is the plain dict kept in ``ConversationState.messages``:
    ``tool_calls`` use the OpenAI-like shape ``{"id", "type", "function": {"name", "arguments"}}``.
    """

    role: Role
    content: MessageContent = ""
    name: str | None = None
    tool_call_id: str | None = None
    tool_calls: list[ToolCallRequest] | None = None

    def to_stored(self) -> dict[str, Any]:
        """Serialize to a JSON-compatible dict (None fields omitted)."""
        content: Any = (
            self.content
            if isinstance(self.content, str)
            else [b.model_dump(exclude_none=True) for b in self.content]
        )
        out: dict[str, Any] = {"role": self.role, "content": content}
        if self.name is not None:
            out["name"] = self.name
        if self.tool_call_id is not None:
            out["tool_call_id"] = self.tool_call_id
        if self.tool_calls:
            out["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.name, "arguments": tc.arguments},
                }
                for tc in self.tool_calls
            ]
        return out

    @classmethod
    def from_stored(cls, data: dict[str, Any]) -> ChatMessage:
        """Build from a stored dict; accepts flat or ``function``-nested tool calls."""
        raw_calls = data.get("tool_calls")
        calls = (
            [
                ToolCallRequest(
                    id=tc["id"],
                    name=(tc.get("function") or tc)["name"],
                    arguments=(tc.get("function") or tc).get("arguments") or {},
                )
                for tc in raw_calls
            ]
            if isinstance(raw_calls, list) and raw_calls
            else None
        )
        return cls(
            role=data.get("role", "user"),
            content=data.get("content", ""),
            name=data.get("name"),
            tool_call_id=data.get("tool_call_id"),
            tool_calls=calls,
        )


def user_content(message: str, attachments: Sequence[dict[str, Any]] = ()) -> MessageContent:
    """Build user content: plain text, or text + image blocks for image/PDF attachments."""
    if not attachments:
        return message
    blocks: list[ContentBlock] = [TextBlock(text=message)]
    for att in attachments:
        media_type = att.get("media_type", "")
        if media_type.startswith("image/") or media_type == "application/pdf":
            blocks.append(
                ImageBlock(
                    source=ImageSource(type="base64", data=att["data"], media_type=media_type)
                )
            )
    return blocks


class Usage(BaseModel):
    """Token usage. ``cache_*`` are None when the provider does not report them."""

    input_tokens: int = Field(0, ge=0)
    output_tokens: int = Field(0, ge=0)
    total_tokens: int = Field(0, ge=0)
    cache_read_tokens: int | None = None
    cache_creation_tokens: int | None = None

    @classmethod
    def aggregate(cls, usages: Iterable[Usage | None]) -> Usage:
        """Sum usage over all calls. ``None`` entries (usage missing) are skipped.

        A missing ``total_tokens`` is treated as input + output per call (callers
        build it that way); an optional cache field stays None unless some call reports it.
        """
        items = [u for u in usages if u is not None]

        def opt(values: list[int | None]) -> int | None:
            present = [v for v in values if v is not None]
            return sum(present) if present else None

        return cls(
            input_tokens=sum(u.input_tokens for u in items),
            output_tokens=sum(u.output_tokens for u in items),
            total_tokens=sum(u.total_tokens for u in items),
            cache_read_tokens=opt([u.cache_read_tokens for u in items]),
            cache_creation_tokens=opt([u.cache_creation_tokens for u in items]),
        )

    @classmethod
    def of(
        cls,
        input_tokens: int,
        output_tokens: int,
        total_tokens: int | None = None,
        cache_read_tokens: int | None = None,
        cache_creation_tokens: int | None = None,
    ) -> Usage:
        """Build a Usage, defaulting total to input + output."""
        return cls(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=input_tokens + output_tokens if total_tokens is None else total_tokens,
            cache_read_tokens=cache_read_tokens,
            cache_creation_tokens=cache_creation_tokens,
        )


ToolFn = Callable[..., Awaitable[Any]]


@dataclass(frozen=True)
class ToolSpec:
    """A tool the model may call: name, description, JSON schema and async callable."""

    name: str
    description: str
    input_schema: dict[str, Any]
    fn: ToolFn


@dataclass(frozen=True)
class ModelSpec:
    """Everything needed to reach a model; the parameters a provider client needs.

    ``provider`` is one of openai, anthropic, groq, azure_openai, openai_compatible,
    ollama, or the test-only ``mock`` (environment ``test``), where
    ``config["replies"]`` is a script replayed one reply per model call, cycled.
    ``environment`` overrides ``settings.environment`` when set.
    """

    provider: str
    model_id: str
    api_key: str | None = None
    base_url: str | None = None
    api_version: str | None = None
    config: dict[str, Any] = field(default_factory=dict)
    environment: str | None = None


@dataclass(frozen=True)
class RunRequest:
    """Input to ``AgentRuntime.run``.

    ``deadline`` is the total time budget in seconds for the whole run.
    """

    model: ModelSpec
    messages: list[ChatMessage]
    tools: list[ToolSpec] = field(default_factory=list)
    system_message: str | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    max_iterations: int = 10
    deadline: float | None = None


@dataclass(frozen=True)
class ToolCallRecord:
    """A tool call made during a run, with its result."""

    id: str
    name: str
    arguments: dict[str, Any]
    result: Any = None
    error: str | None = None


@dataclass(frozen=True)
class RunResult:
    """Outcome of a run.

    ``messages`` is the full list including the input messages; ``usage`` sums
    **all** model calls of the run; ``iterations`` counts model calls.
    """

    text: str
    messages: list[ChatMessage]
    tool_calls: list[ToolCallRecord]
    usage: Usage
    iterations: int


@dataclass(frozen=True)
class CompletionResult:
    """Outcome of a single model call."""

    text: str
    usage: Usage | None = None


@runtime_checkable
class ModelClient(Protocol):
    """An open model handle, safe to share between concurrent ``complete`` calls."""

    def usage(self) -> Usage:
        """Sum of the usage of every ``complete`` call made through this client so far."""
        ...

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> CompletionResult:
        """One model call: messages in, text and usage out."""
        ...


@runtime_checkable
class AgentRuntime(Protocol):
    """Single entry point for all LLM and agent execution.

    Raises ``RuntimeTimeout``, ``MaxIterationsExceeded`` or ``ProviderError``.
    """

    async def run(self, request: RunRequest) -> RunResult:
        """Run the tool loop to a final answer."""
        ...

    async def complete(
        self,
        spec: ModelSpec,
        messages: Sequence[ChatMessage],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> CompletionResult:
        """Single call with its own short-lived client."""
        ...

    def client(self, spec: ModelSpec) -> AsyncContextManager[ModelClient]:
        """Scoped client owning open/close, e.g. ``async with runtime.client(spec) as c``."""
        ...
