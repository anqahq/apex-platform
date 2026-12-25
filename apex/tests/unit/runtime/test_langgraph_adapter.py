import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from apex.runtime import (
    ChatMessage,
    MaxIterationsExceeded,
    ModelSpec,
    ProviderError,
    RunRequest,
    RuntimeTimeout,
    ToolSpec,
)
from apex.runtime.langgraph_adapter import LangGraphRuntime
from apex.runtime.retry import RetryPolicy

SPEC = ModelSpec(provider="mock", model_id="m", environment="test")
USER = [ChatMessage(role="user", content="hi")]


def text(content: str, i: int = 10, o: int = 5, **details: int) -> AIMessage:
    return AIMessage(
        content=content,
        usage_metadata={
            "input_tokens": i,
            "output_tokens": o,
            "total_tokens": i + o,
            "input_token_details": details,  # type: ignore[typeddict-item]
        },
    )


def call(name: str = "echo", cid: str = "c1", i: int = 20, o: int = 7) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"id": cid, "name": name, "args": {"q": "x"}, "type": "tool_call"}],
        usage_metadata={"input_tokens": i, "output_tokens": o, "total_tokens": i + o},
    )


class FakeModel(GenericFakeChatModel):
    """Replays outcomes in order; an Exception outcome is raised. Supports bind_tools."""

    outcomes: Any = None
    calls: int = 0

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        return self

    async def _agenerate(self, messages: Any, stop: Any = None, run_manager: Any = None, **kw: Any) -> Any:
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        if callable(outcome):
            outcome = await outcome()
        from langchain_core.outputs import ChatGeneration, ChatResult

        return ChatResult(generations=[ChatGeneration(message=outcome)])


def fake(outcomes: list[Any]) -> FakeModel:
    it: Iterator[AIMessage] = iter([])
    return FakeModel(messages=it, outcomes=list(outcomes))


def runtime(model: FakeModel, **kw: Any) -> tuple[LangGraphRuntime, list[float]]:
    sleeps: list[float] = []

    async def sleep(d: float) -> None:
        sleeps.append(d)

    return LangGraphRuntime(lambda _s: model, sleep=sleep, **kw), sleeps


async def echo(args: dict[str, Any]) -> str:
    return f"echo:{args['q']}"


ECHO = ToolSpec(name="echo", description="d", input_schema={"type": "object"}, fn=echo)


class HttpError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"http {status_code}")
        self.status_code = status_code


async def test_plain_answer() -> None:
    rt, _ = runtime(fake([text("hello")]))
    r = await rt.run(RunRequest(model=SPEC, messages=USER, system_message="sys"))
    assert r.text == "hello"
    assert r.iterations == 1
    assert [m.role for m in r.messages] == ["user", "assistant"]
    assert r.usage.total_tokens == 15


async def test_one_tool_call() -> None:
    rt, _ = runtime(fake([call(), text("done")]))
    r = await rt.run(RunRequest(model=SPEC, messages=USER, tools=[ECHO]))
    assert r.text == "done"
    assert r.iterations == 2
    assert [m.role for m in r.messages] == ["user", "assistant", "tool", "assistant"]
    assert r.messages[2].content == "echo:x"
    assert [(t.name, t.arguments, t.result) for t in r.tool_calls] == [
        ("echo", {"q": "x"}, "echo:x")
    ]


async def test_tool_exception_returned_to_model() -> None:
    async def boom(args: dict[str, Any]) -> str:
        raise ValueError("bad")

    tool = ToolSpec(name="echo", description="d", input_schema={}, fn=boom)
    rt, _ = runtime(fake([call(), call("nope", "c2"), text("ok")]))
    r = await rt.run(RunRequest(model=SPEC, messages=USER, tools=[tool]))
    tools = [m.content for m in r.messages if m.role == "tool"]
    assert tools == ["Error executing tool: bad", "Error: Tool 'nope' not found"]
    assert r.text == "ok"


async def test_max_iterations_cap() -> None:
    model = fake([call(cid=f"c{i}") for i in range(5)])
    rt, _ = runtime(model)
    with pytest.raises(MaxIterationsExceeded):
        await rt.run(RunRequest(model=SPEC, messages=USER, tools=[ECHO], max_iterations=3))
    assert model.calls == 3


async def test_retry_then_success() -> None:
    model = fake([HttpError(503), HttpError(429), text("ok")])
    rt, sleeps = runtime(model)
    r = await rt.run(RunRequest(model=SPEC, messages=USER))
    assert r.text == "ok"
    assert model.calls == 3
    assert len(sleeps) == 2
    assert r.usage.total_tokens == 15


async def test_retry_exhausted_and_non_retryable() -> None:
    rt, _ = runtime(fake([HttpError(500)] * 3), retry=RetryPolicy(max_attempts=3))
    with pytest.raises(ProviderError) as ei:
        await rt.run(RunRequest(model=SPEC, messages=USER))
    assert ei.value.retryable and ei.value.status_code == 500

    model = fake([HttpError(400), text("never")])
    rt, _ = runtime(model)
    with pytest.raises(ProviderError) as ei:
        await rt.run(RunRequest(model=SPEC, messages=USER))
    assert not ei.value.retryable
    assert model.calls == 1


async def test_deadline_exceeded() -> None:
    async def slow() -> AIMessage:
        await asyncio.sleep(5)
        return text("late")

    rt, _ = runtime(fake([slow]))
    with pytest.raises(RuntimeTimeout):
        await rt.run(RunRequest(model=SPEC, messages=USER, deadline=0.05))


async def test_usage_summed_over_two_calls_with_cache() -> None:
    rt, _ = runtime(fake([call(i=20, o=7), text("done", 10, 5, cache_read=4, cache_creation=2)]))
    r = await rt.run(RunRequest(model=SPEC, messages=USER, tools=[ECHO]))
    assert (r.usage.input_tokens, r.usage.output_tokens, r.usage.total_tokens) == (30, 12, 42)
    assert r.usage.cache_read_tokens == 4
    assert r.usage.cache_creation_tokens == 2


async def test_complete() -> None:
    rt, _ = runtime(fake([text("pong", 3, 1)]))
    r = await rt.complete(SPEC, USER, temperature=0.0, max_tokens=5)
    assert r.text == "pong"
    assert r.usage is not None and r.usage.total_tokens == 4
