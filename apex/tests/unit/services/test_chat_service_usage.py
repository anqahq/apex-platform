"""ChatService records quota usage summed over every model call of a tool loop."""

import dataclasses
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from conduit.schema.responses import FunctionCall, Response, ToolCall
from conduit.schema.responses import Usage as CUsage

from apex.core.config import settings
from apex.runtime import RunRequest, ToolSpec
from apex.runtime.conduit_adapter import ConduitRuntime
from apex.services.chat_service import ChatService


async def _echo(args):
    return "echo"


ECHO = ToolSpec(name="echo", description="d", input_schema={"type": "object"}, fn=_echo)


class _Model:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)

    async def chat(self, messages, options=None):
        return self.outcomes.pop(0)


class _ToolInjectingRuntime(ConduitRuntime):
    async def run(self, request: RunRequest):
        self.deadline_seen = request.deadline
        return await super().run(dataclasses.replace(request, tools=[ECHO]))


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
    model = _Model(
        [
            Response(
                content="",
                usage=CUsage(input_tokens=20, output_tokens=7),
                tool_calls=[ToolCall(id="c1", function=FunctionCall(name="echo", arguments={}))],
            ),
            Response(content="done", usage=CUsage(input_tokens=30, output_tokens=3)),
        ]
    )
    runtime = _ToolInjectingRuntime(lambda _s: model, interceptors=[])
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
    assert runtime.deadline_seen == settings.agent_deadline_seconds
