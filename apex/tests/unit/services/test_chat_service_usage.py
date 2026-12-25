"""ChatService records quota usage summed over every model call of a tool loop."""

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from apex.core.config import settings
from apex.runtime import ChatMessage, RunRequest, RunResult, Usage
from apex.services.chat_service import ChatService


class _FakeRuntime:
    """Returns a result whose usage is already summed over a two-call tool loop."""

    def __init__(self, usage: Usage) -> None:
        self.usage = usage
        self.requests: list[RunRequest] = []

    @asynccontextmanager
    async def client(self, spec):
        yield MagicMock()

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
