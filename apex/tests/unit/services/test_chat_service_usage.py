"""ChatService records quota usage summed over every model call of a tool loop."""

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from apex.core.config import settings
from apex.runtime import ChatMessage, RunRequest, RunResult, Usage
from apex.services.chat_service import ChatService


class _FakeRuntime:
    """Returns a result whose usage is already summed over a two-call tool loop."""

    def __init__(self, usage: Usage, nested: Usage | None = None) -> None:
        self.usage = usage
        self.nested = nested or Usage()
        self.requests: list[RunRequest] = []

    @asynccontextmanager
    async def client(self, spec):
        client = MagicMock()
        client.usage.return_value = self.nested
        yield client

    async def run(self, request: RunRequest) -> RunResult:
        self.requests.append(request)
        return RunResult(
            text="done",
            messages=[*request.messages, ChatMessage(role="assistant", content="done")],
            tool_calls=[],
            usage=self.usage,
            iterations=2,
        )


def _agent() -> MagicMock:
    agent = MagicMock()
    agent.id, agent.name, agent.organization_id = uuid4(), "A", uuid4()
    agent.system_message = None
    agent.max_iterations = 5
    agent.temperature = agent.max_tokens = None
    agent.guardrail_config = agent.accepted_mime_types = None
    agent.agent_tools = []
    agent.pii_config = {}
    conn = MagicMock()
    conn.provider = conn.connection_type = "openai"
    conn.auth_type = "none"
    conn.base_url = None
    conn.config = {}
    agent.model_ref.connection = conn
    agent.model_ref.runtime_id = "m"
    agent.model_ref.config = {}
    return agent


async def test_quota_record_receives_usage_summed_over_tool_loop():
    runtime = _FakeRuntime(Usage.aggregate([Usage.of(20, 7), Usage.of(30, 3)]))
    agent = _agent()
    agent_repo = AsyncMock()
    agent_repo.get_with_tools = AsyncMock(return_value=agent)
    quota = AsyncMock()
    svc = ChatService(
        agent_repo=agent_repo,
        tool_repo=AsyncMock(),
        agent_tool_repo=AsyncMock(),
        rag_tool_service=AsyncMock(),
        quota_service=quota,
        runtime=runtime,
    )

    await svc.chat(agent.id, "hi", agent.organization_id, principal="p")

    quota.record.assert_awaited_once_with(agent.organization_id, 60)
    assert runtime.requests[0].deadline == settings.agent_deadline_seconds


async def test_usage_includes_nested_calls_of_the_request_client():
    from apex.runtime.factory import build_runtime
    from apex.runtime.contract import ToolSpec

    agent = _agent()
    tool_model = MagicMock()
    tool_model.tool_type, tool_model.name = "rag", "kb-rag-x"
    tool_model.knowledge_base_id = uuid4()
    agent.agent_tools = [MagicMock(tool=tool_model)]
    agent.model_ref.connection.provider = agent.model_ref.connection.connection_type = "mock"
    agent.model_ref.config = {
        "replies": [
            {"tool_call": {"name": "kb", "arguments": {}}},
            "rag answer",
            "final",
        ]
    }

    rag = AsyncMock()

    async def spec_from_db(tm, *, client, self_querying_enabled):
        async def fn(args):
            return (await client.complete([ChatMessage(role="user", content="q")])).text

        return ToolSpec(name="kb", description="d", input_schema={"type": "object"}, fn=fn)

    rag.create_tool_spec_from_db = spec_from_db
    agent_repo = AsyncMock()
    agent_repo.get_with_tools = AsyncMock(return_value=agent)
    quota = AsyncMock()
    svc = ChatService(
        agent_repo=agent_repo,
        tool_repo=AsyncMock(),
        agent_tool_repo=AsyncMock(),
        rag_tool_service=rag,
        quota_service=quota,
        runtime=build_runtime("langgraph"),
    )
    old = settings.environment
    settings.environment = "test"
    try:
        out = await svc.chat(agent.id, "hi", agent.organization_id, principal="p")
    finally:
        settings.environment = old

    # two agent-loop calls + one RAG generation, 15 tokens each
    assert out["content"] == "final"
    assert out["usage"]["total_tokens"] == 45
    quota.record.assert_awaited_once_with(agent.organization_id, 45)


async def test_quota_adds_client_usage_to_run_usage():
    runtime = _FakeRuntime(Usage.of(20, 7), nested=Usage.of(5, 5))
    agent = _agent()
    agent_repo = AsyncMock()
    agent_repo.get_with_tools = AsyncMock(return_value=agent)
    quota = AsyncMock()
    svc = ChatService(
        agent_repo=agent_repo, tool_repo=AsyncMock(), agent_tool_repo=AsyncMock(),
        rag_tool_service=AsyncMock(), quota_service=quota, runtime=runtime,
    )
    out = await svc.chat(agent.id, "hi", agent.organization_id, principal="p")
    assert out["usage"]["total_tokens"] == 37
    quota.record.assert_awaited_once_with(agent.organization_id, 37)
