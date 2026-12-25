"""Runtime-swap contract: the same scripted scenarios must hold on both runtimes."""

from typing import Any

import pytest

from apex.runtime import (
    ChatMessage,
    MaxIterationsExceeded,
    ModelSpec,
    RunRequest,
    ToolSpec,
)
from apex.runtime.factory import build_runtime

USER = [ChatMessage(role="user", content="hi")]


def spec(*replies: Any) -> ModelSpec:
    return ModelSpec(
        provider="mock", model_id="m", config={"replies": list(replies)}, environment="test"
    )


async def echo(args: dict[str, Any]) -> str:
    return f"echo:{args['q']}"


ECHO = ToolSpec(name="echo", description="d", input_schema={"type": "object"}, fn=echo)
CALL = {"tool_call": {"name": "echo", "arguments": {"q": "x"}, "id": "c1"}}

runtimes = pytest.mark.parametrize("name", ["conduit", "langgraph"])


@runtimes
async def test_plain_reply(name: str) -> None:
    r = await build_runtime(name).run(RunRequest(model=spec("hello"), messages=USER))
    assert r.text == "hello"
    assert r.iterations == 1
    assert r.tool_calls == []


@runtimes
async def test_tool_call_then_text(name: str) -> None:
    r = await build_runtime(name).run(
        RunRequest(model=spec(CALL, "done"), messages=USER, tools=[ECHO])
    )
    assert r.text == "done"
    assert [(t.name, t.arguments, t.result) for t in r.tool_calls] == [
        ("echo", {"q": "x"}, "echo:x")
    ]
    assert [m.role for m in r.messages] == ["user", "assistant", "tool", "assistant"]


@runtimes
async def test_usage_summed_over_calls(name: str) -> None:
    r = await build_runtime(name).run(
        RunRequest(model=spec(CALL, "done"), messages=USER, tools=[ECHO])
    )
    assert r.iterations == 2
    assert (r.usage.input_tokens, r.usage.output_tokens, r.usage.total_tokens) == (20, 10, 30)


@runtimes
async def test_max_iterations(name: str) -> None:
    with pytest.raises(MaxIterationsExceeded):
        await build_runtime(name).run(
            RunRequest(model=spec(CALL), messages=USER, tools=[ECHO], max_iterations=2)
        )


@runtimes
async def test_complete_one_reply_per_call(name: str) -> None:
    rt = build_runtime(name)
    s = spec("a", "b")
    async with rt.client(s) as client:
        first = await client.complete(USER)
        second = await client.complete(USER)
    assert (first.text, second.text) == ("a", "b")
    assert first.usage is not None and first.usage.total_tokens == 15
