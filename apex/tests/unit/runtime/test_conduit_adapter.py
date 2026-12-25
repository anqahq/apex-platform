import asyncio

import pytest
from conduit.errors import ProviderError as ConduitProviderError
from conduit.errors import RateLimitError
from conduit.schema.responses import FunctionCall, Response, ToolCall, Usage as CUsage

from apex.runtime import (
    ChatMessage,
    MaxIterationsExceeded,
    ModelSpec,
    ProviderError,
    RunRequest,
    RuntimeTimeout,
    ToolSpec,
)
from apex.runtime.conduit_adapter import ConduitRuntime, RetryPolicy

SPEC = ModelSpec(provider="mock", model_id="m", environment="test")


def text(content: str, i: int = 10, o: int = 5) -> Response:
    return Response(content=content, usage=CUsage(input_tokens=i, output_tokens=o))


def call(name: str = "echo", cid: str = "c1") -> Response:
    return Response(
        content="",
        usage=CUsage(input_tokens=20, output_tokens=7),
        tool_calls=[ToolCall(id=cid, function=FunctionCall(name=name, arguments={"q": "x"}))],
    )


class FakeModel:
    """Replays outcomes in order; an Exception outcome is raised."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    async def chat(self, messages, options=None):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        if callable(outcome):
            return await outcome()
        return outcome


def runtime(model, **kw):
    sleeps: list[float] = []

    async def sleep(d: float) -> None:
        sleeps.append(d)

    rt = ConduitRuntime(lambda _s: model, interceptors=[], sleep=sleep, **kw)
    return rt, sleeps


def request(**kw) -> RunRequest:
    return RunRequest(
        model=SPEC, messages=[ChatMessage(role="user", content="hi")], **kw
    )


async def echo(args):
    return f"echo:{args['q']}"


ECHO = ToolSpec(name="echo", description="d", input_schema={"type": "object"}, fn=echo)


async def test_retry_fails_twice_then_succeeds():
    model = FakeModel([RateLimitError("429"), ConduitProviderError("x", status_code=503), text("ok")])
    rt, sleeps = runtime(model)
    result = await rt.run(request())
    assert result.text == "ok" and model.calls == 3
    assert len(sleeps) == 2 and sleeps[1] > sleeps[0]
    assert result.usage.total_tokens == 15


async def test_retry_is_bounded_and_maps_error():
    model = FakeModel([RateLimitError("429")] * 3)
    rt, _ = runtime(model, retry=RetryPolicy(max_attempts=3))
    with pytest.raises(ProviderError) as exc:
        await rt.run(request())
    assert exc.value.retryable and model.calls == 3


async def test_non_retryable_error_not_retried():
    model = FakeModel([ConduitProviderError("bad", status_code=400)])
    rt, sleeps = runtime(model)
    with pytest.raises(ProviderError) as exc:
        await rt.run(request())
    assert not exc.value.retryable and model.calls == 1 and sleeps == []


async def test_deadline_exceeded():
    async def slow():
        await asyncio.sleep(5)
        return text("late")

    rt, _ = runtime(FakeModel([slow]))
    with pytest.raises(RuntimeTimeout):
        await rt.run(request(deadline=0.05))


async def test_usage_summed_over_tool_loop_and_tool_calls_recorded():
    model = FakeModel([call(), text("done", 30, 3)])
    rt, _ = runtime(model)
    result = await rt.run(request(tools=[ECHO], system_message="sys"))
    assert result.iterations == 2
    assert (result.usage.input_tokens, result.usage.output_tokens, result.usage.total_tokens) == (
        50,
        10,
        60,
    )
    assert [(t.name, t.result) for t in result.tool_calls] == [("echo", "echo:x")]
    assert [m.role for m in result.messages] == ["user", "assistant", "tool", "assistant"]


async def test_max_iterations_mapped():
    rt, _ = runtime(FakeModel([call(cid="a"), call(cid="b")]))
    with pytest.raises(MaxIterationsExceeded):
        await rt.run(request(tools=[ECHO], max_iterations=2))


async def test_complete_returns_text_and_usage():
    rt, _ = runtime(FakeModel([text("hello")]))
    out = await rt.complete(SPEC, [ChatMessage(role="user", content="hi")], max_tokens=5)
    assert out.text == "hello" and out.usage is not None and out.usage.total_tokens == 15


async def test_retry_skipped_when_backoff_exceeds_remaining_time():
    model = FakeModel([RateLimitError("429"), text("ok")])
    rt, sleeps = runtime(model, retry=RetryPolicy(initial_delay=10, max_delay=10, jitter=0))
    with pytest.raises(ProviderError):
        await rt.run(request(deadline=5))
    assert model.calls == 1 and sleeps == []


async def test_inner_timeout_error_is_not_reported_as_deadline():
    rt, _ = runtime(FakeModel([TimeoutError("boom")]), retry=RetryPolicy(max_attempts=1))
    with pytest.raises(ProviderError) as exc:
        await rt.run(request(deadline=60))
    assert not isinstance(exc.value, RuntimeTimeout)


async def test_provider_error_carries_status_and_retry_after():
    model = FakeModel([RateLimitError("429", retry_after=3.0)])
    rt, _ = runtime(model, retry=RetryPolicy(max_attempts=1))
    with pytest.raises(ProviderError) as exc:
        await rt.run(request())
    assert exc.value.retry_after == 3.0
    model = FakeModel([ConduitProviderError("x", status_code=503)])
    rt, _ = runtime(model, retry=RetryPolicy(max_attempts=1))
    with pytest.raises(ProviderError) as exc:
        await rt.run(request())
    assert exc.value.status_code == 503


async def test_mock_spec_outside_test_environment_rejected_before_adapter():
    from apex.runtime import validate_model_spec

    spec = ModelSpec(provider="mock", model_id="m", environment="production")
    with pytest.raises(ValueError):
        validate_model_spec(spec)
    built = []
    rt = ConduitRuntime(lambda s: built.append(s), interceptors=[])  # type: ignore[arg-type, return-value]
    with pytest.raises(ValueError):
        await rt.run(RunRequest(model=spec, messages=[ChatMessage(role="user", content="hi")]))
    assert built == []
    validate_model_spec(ModelSpec(provider="mock", model_id="m", environment="test"))


async def test_conduit_timeout_is_retryable_provider_error_not_runtime_timeout():
    from conduit.errors import TimeoutError as ConduitTimeoutError

    rt, _ = runtime(FakeModel([ConduitTimeoutError("slow")]), retry=RetryPolicy(max_attempts=1))
    with pytest.raises(ProviderError) as exc:
        await rt.run(request(deadline=60))
    assert exc.value.retryable and not isinstance(exc.value, RuntimeTimeout)
