"""ChatService with an agent view (replay): runs the view's config, never the stored agent's."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from apex.runtime import RunRequest, Usage
from apex.services.agent_overlay import ToolLink, view_of
from apex.services.chat_service import ChatService
from tests.unit.services.test_chat_service_usage import _agent, _FakeRuntime


def _service(agent, runtime, **kwargs) -> ChatService:
    agent_repo = AsyncMock()
    agent_repo.get_with_tools = AsyncMock(return_value=agent)
    return ChatService(
        agent_repo=agent_repo,
        tool_repo=AsyncMock(),
        agent_tool_repo=AsyncMock(),
        rag_tool_service=AsyncMock(),
        runtime=runtime,
        **kwargs,
    )


def _real_view(agent):
    agent.name = "A"
    agent.accepted_mime_types = None
    agent.self_querying_enabled = False
    agent.config = {}
    return view_of(agent)


async def test_agent_view_config_is_what_runs():
    agent = _agent()
    agent.system_message = "stored prompt"
    view = replace(_real_view(agent), system_message="draft prompt", max_iterations=3)
    runtime = _FakeRuntime(Usage.of(1, 1))

    await _service(agent, runtime).chat(
        agent.id, "hi", agent.organization_id, principal="p", agent_view=view
    )

    request: RunRequest = runtime.requests[0]
    assert request.system_message == "draft prompt"
    assert request.max_iterations == 3
    assert agent.system_message == "stored prompt"


async def test_agent_view_of_another_org_agent_is_still_refused():
    from apex.core.exceptions import ValidationError
    import pytest

    agent = _agent()
    view = _real_view(agent)
    with pytest.raises(ValidationError):
        await _service(agent, _FakeRuntime(Usage.of(1, 1))).chat(
            agent.id, "hi", uuid4(), principal="p", agent_view=view
        )


async def test_replay_records_event_and_quota_but_fires_no_webhook():
    agent = _agent()
    events, webhooks, quota = AsyncMock(), AsyncMock(), AsyncMock()

    await _service(
        agent,
        _FakeRuntime(Usage.of(5, 5)),
        chat_event_repo=events,
        webhook_service=webhooks,
        quota_service=quota,
    ).chat(agent.id, "hi", agent.organization_id, principal="p", source="replay")

    assert events.record.call_args.kwargs["source"] == "replay"
    quota.record.assert_awaited_once()
    webhooks.fire_event.assert_not_awaited()


async def test_webhook_still_fires_for_normal_chat():
    agent = _agent()
    webhooks = AsyncMock()

    await _service(agent, _FakeRuntime(Usage.of(5, 5)), webhook_service=webhooks).chat(
        agent.id, "hi", agent.organization_id, principal="p"
    )

    webhooks.fire_event.assert_awaited_once()


async def test_replay_builds_api_tools_in_replay_mode():
    agent = _agent()
    tool = MagicMock()
    tool.tool_type = "api"
    api = MagicMock()
    view = replace(_real_view(agent), agent_tools=(ToolLink(tool),))
    svc = _service(agent, _FakeRuntime(Usage.of(1, 1)), api_tool_service=api)

    await svc.chat(
        agent.id, "hi", agent.organization_id, principal="p", source="replay", agent_view=view
    )
    api.create_tool_spec.assert_called_once_with(tool, replay=True)

    api.reset_mock()
    await svc.chat(agent.id, "hi", agent.organization_id, principal="p", agent_view=view)
    api.create_tool_spec.assert_called_once_with(tool, replay=False)


def _pii_service(agent, *, scan_failed: bool, found: bool = False, service_kwargs=None, **cfg):
    from apex.services.pii_detector import PiiResult

    agent.pii_config = {"categories": ["name"], **cfg}
    detector = MagicMock()
    detector.scan = AsyncMock(
        return_value=PiiResult([], {}, "", found=found, llm_scan_failed=scan_failed)
    )
    return _service(
        agent, _FakeRuntime(Usage.of(1, 1)), pii_detector=detector, **(service_kwargs or {})
    )


async def test_input_scan_outage_is_a_processing_error_not_a_block():
    import pytest

    from apex.core.exceptions import InputBlockedError, ProcessingError

    agent = _agent()
    svc = _pii_service(agent, scan_failed=True, input_action="block")

    with pytest.raises(ProcessingError) as raised:
        await svc.chat(agent.id, "hi", agent.organization_id, principal="p", source="replay")

    assert not isinstance(raised.value, InputBlockedError)


async def test_input_with_pii_is_still_a_block():
    import pytest

    from apex.core.exceptions import InputBlockedError

    agent = _agent()
    svc = _pii_service(agent, scan_failed=False, found=True, input_action="block")

    with pytest.raises(InputBlockedError):
        await svc.chat(agent.id, "hi", agent.organization_id, principal="p", source="replay")


async def test_output_scan_outage_fails_a_replay_instead_of_swapping_a_refusal():
    import pytest

    from apex.core.exceptions import ProcessingError

    agent = _agent()
    svc = _pii_service(agent, scan_failed=True, output_action="block")

    with pytest.raises(ProcessingError):
        await svc.chat(agent.id, "hi", agent.organization_id, principal="p", source="replay")


async def test_output_scan_outage_in_a_replay_still_counts_the_tokens_against_the_quota():
    import pytest

    from apex.core.exceptions import ProcessingError

    agent = _agent()
    quota = AsyncMock()
    svc = _pii_service(
        agent, scan_failed=True, output_action="block", service_kwargs={"quota_service": quota}
    )

    with pytest.raises(ProcessingError):
        await svc.chat(agent.id, "hi", agent.organization_id, principal="p", source="replay")

    quota.record.assert_awaited_once_with(agent.organization_id, 2)


async def test_output_scan_outage_in_normal_chat_still_withholds_the_answer():
    agent = _agent()
    svc = _pii_service(agent, scan_failed=True, output_action="block")

    result = await svc.chat(agent.id, "hi", agent.organization_id, principal="p")

    assert "removed" in result["content"]
