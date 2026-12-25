"""LLM tracing: ``apex.chat`` > ``apex.run`` > ``gen_ai.chat`` / ``apex.tool`` spans."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from apex.core.config import settings
from apex.runtime import ChatMessage, ToolSpec
from apex.runtime.factory import build_runtime
from apex.services.chat_service import ChatService
from tests.unit.services.test_chat_service_usage import _agent

SECRETS = ["SECRET-USER-TEXT", "rag answer", "SECRET-FINAL", "SECRET-ARG", "SECRET-RESULT"]


async def test_chat_spans_with_mock_provider():
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("test")

    agent = _agent()
    tool_model = MagicMock()
    tool_model.tool_type, tool_model.name = "rag", "kb-rag-x"
    tool_model.knowledge_base_id = uuid4()
    agent.agent_tools = [MagicMock(tool=tool_model)]
    agent.model_ref.connection.provider = agent.model_ref.connection.connection_type = "mock"
    agent.model_ref.config = {
        "replies": [
            {"tool_call": {"name": "kb", "arguments": {"q": "SECRET-ARG"}}},
            "rag answer",
            "SECRET-FINAL",
        ]
    }
    rag = AsyncMock()

    async def spec_from_db(tm, *, client, self_querying_enabled):
        async def fn(args):
            await client.complete([ChatMessage(role="user", content="q")])
            return "SECRET-RESULT"

        return ToolSpec(name="kb", description="d", input_schema={"type": "object"}, fn=fn)

    rag.create_tool_spec_from_db = spec_from_db
    agent_repo = AsyncMock()
    agent_repo.get_with_tools = AsyncMock(return_value=agent)
    conversation_id = uuid4()
    svc = ChatService(
        agent_repo=agent_repo,
        tool_repo=AsyncMock(),
        agent_tool_repo=AsyncMock(),
        rag_tool_service=rag,
        runtime=build_runtime("langgraph", tracer=tracer),
        tracer=tracer,
    )
    old = settings.environment
    settings.environment = "test"
    try:
        out = await svc.chat(
            agent.id, "SECRET-USER-TEXT", agent.organization_id, principal="p",
            conversation_id=conversation_id,
        )
    finally:
        settings.environment = old

    spans = exporter.get_finished_spans()
    by_name = lambda n: [s for s in spans if s.name == n]  # noqa: E731
    (chat,), (run,), (tool,) = by_name("apex.chat"), by_name("apex.run"), by_name("apex.tool")
    assert len(by_name("gen_ai.chat")) == 3
    assert len({s.context.trace_id for s in spans}) == 1
    assert run.parent.span_id == chat.context.span_id
    assert tool.parent.span_id == run.context.span_id

    assert run.attributes["gen_ai.usage.input_tokens"] == 20
    assert run.attributes["gen_ai.usage.output_tokens"] == 10
    assert run.attributes["apex.run.iterations"] == 2
    usage = out["usage"]
    assert chat.attributes["gen_ai.usage.input_tokens"] == usage["input_tokens"] == 30
    assert chat.attributes["gen_ai.usage.output_tokens"] == usage["output_tokens"] == 15
    assert chat.attributes["apex.org_id"] == str(agent.organization_id)
    assert chat.attributes["apex.agent_id"] == str(agent.id)
    assert chat.attributes["langfuse.session.id"] == str(conversation_id)
    assert tool.attributes["gen_ai.tool.name"] == "kb"
    assert tool.attributes["apex.tool.success"] is True
    for g in by_name("gen_ai.chat"):
        assert g.attributes["gen_ai.request.model"] == "m"
        assert g.attributes["gen_ai.usage.input_tokens"] == 10
        assert g.attributes["apex.llm.attempts"] == 1

    dump = repr([(s.attributes, s.events, s.status.description) for s in spans])
    for text in SECRETS:
        assert text not in dump
