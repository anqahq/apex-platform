"""Single-call LLM uses (judge, guardrail, query parser, RAG answer chain) go through the runtime."""

import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from apex.interceptors.llm_logging import LlmLogConfig, log_llm_request, log_llm_response
from apex.ml.evaluation.judge import JudgeConfig, TurnInput, run_judge
from apex.ml.rag.answer_chain import AnswerChain
from apex.ml.rag.query_parser import QueryParser
from apex.runtime import ChatMessage, CompletionResult, ModelSpec
from apex.runtime.conduit_adapter import ConduitRuntime
from apex.services.guardrail_service import GuardrailService


def _client(text: str) -> AsyncMock:
    client = AsyncMock()
    client.complete = AsyncMock(return_value=CompletionResult(text=text))
    return client


@pytest.mark.asyncio
async def test_run_judge_uses_shared_client():
    client = _client(json.dumps({"scores": {"accuracy": 4}, "comment": "ok"}))
    config = JudgeConfig(model="m", provider="mock", prompt_template="{{ user_message }}")
    result = await run_judge(TurnInput("q", "a"), config, client=client)
    assert result.scores == {"accuracy": 4.0}
    kwargs = client.complete.await_args.kwargs
    assert kwargs == {"temperature": 0.0, "max_tokens": 1024}


@pytest.mark.asyncio
async def test_run_judge_without_client_makes_one_runtime_complete_call():
    spec_seen: list[ModelSpec] = []

    class Rt:
        async def complete(self, spec, messages, *, temperature=None, max_tokens=None):
            spec_seen.append(spec)
            return CompletionResult(text='{"scores": {"tone": 5}}')

    config = JudgeConfig(model="m", provider="ollama", prompt_template="x")
    result = await run_judge(TurnInput("q", "a"), config, runtime=Rt())  # type: ignore[arg-type]
    assert result.scores == {"tone": 5.0}
    assert spec_seen[0].provider == "ollama"


@pytest.mark.asyncio
async def test_off_topic_llm_check_uses_client():
    client = _client("no")
    assert await GuardrailService._check_off_topic_llm("hi", "cooking", client) is True
    assert client.complete.await_args.kwargs == {"max_tokens": 5, "temperature": 0.0}
    assert await GuardrailService._check_off_topic_llm("hi", "cooking", _client("Yes")) is False


@pytest.mark.asyncio
async def test_off_topic_llm_check_fails_open():
    client = AsyncMock()
    client.complete = AsyncMock(side_effect=RuntimeError("boom"))
    assert await GuardrailService._check_off_topic_llm("hi", "cooking", client) is False


@pytest.mark.asyncio
async def test_query_parser_uses_client():
    client = _client('{"filters": {"year": 2024}, "query": "revenue"}')
    parsed = await QueryParser(client).parse("revenue 2024")
    assert parsed.filters == {"year": "2024"} and parsed.query == "revenue"


@pytest.mark.asyncio
async def test_answer_chain_makes_exactly_one_model_call():
    doc = SimpleNamespace(content="Paris is the capital.", metadata={})
    retriever = AsyncMock()
    retriever.retrieve = AsyncMock(return_value=[SimpleNamespace(document=doc, score=0.9)])
    client = _client("Paris.")
    chain = AnswerChain(client=client, retriever=retriever, template="{context}|{question}", k=3)

    out = await chain("capital?", pre_filters={"a": "b"})

    assert client.complete.await_count == 1
    sent = client.complete.await_args.args[0]
    assert sent[0].content == "[1] Paris is the capital.|capital?"
    retriever.retrieve.assert_awaited_once_with("capital?", k=3, metadata_filters={"a": "b"})
    assert out["answer"] == "Paris." and out["sources"] == [doc] and out["scores"] == [0.9]


@pytest.mark.asyncio
async def test_mock_script_is_shared_between_client_and_run():
    """One script spans a runtime's clients (tools, guardrails) and its agent loop."""
    spec = ModelSpec(provider="mock", model_id="m", config={"replies": ["one", "two"]}, environment="test")
    rt = ConduitRuntime(interceptors=[])
    msgs = [ChatMessage(role="user", content="hi")]
    async with rt.client(spec) as client:
        assert (await client.complete(msgs)).text == "one"
    assert (await rt.complete(spec, msgs)).text == "two"


def test_llm_logging_keeps_level_and_preview(caplog):
    logger = logging.getLogger("apex.services.chat_service.llm")
    cfg = LlmLogConfig(logger=logger, level=logging.DEBUG, content_max_len=10)
    with caplog.at_level(logging.DEBUG, logger=logger.name):
        log_llm_request(cfg, [ChatMessage(role="user", content="x" * 50)])
        log_llm_response(cfg, ChatMessage(role="assistant", content="ok"), None)
    text = caplog.text
    assert "x" * 10 + "..." in text and "x" * 11 not in text
    assert "LLM response: ok" in text
