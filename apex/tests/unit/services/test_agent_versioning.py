"""Unit tests for AgentService versioning behaviour (mocked repos)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from apex.services.agent_service import AgentService


def _make_agent(*, system_message="hello", model_ref_id=None, org_id=None):
    agent = MagicMock()
    agent.id = uuid4()
    agent.organization_id = org_id or uuid4()
    agent.system_message = system_message
    agent.model_ref_id = model_ref_id or uuid4()
    agent.guardrail_config = None
    agent.pii_config = None
    agent.max_iterations = 10
    agent.temperature = None
    agent.max_tokens = None
    agent.config = {}
    agent.name, agent.description = "Agent", "about"
    agent.self_querying_enabled, agent.accepted_mime_types = False, ["image/png"]
    return agent


def _make_service(agent, agent_tools=None):
    agent_repo = AsyncMock()
    agent_repo.get.return_value = agent
    agent_repo.get_with_tools.return_value = agent
    agent_repo.update.return_value = agent

    tool_repo = AsyncMock()
    tool_repo.get.return_value = None

    agent_tool_repo = AsyncMock()
    agent_tool_repo.get_by_agent.return_value = agent_tools or []

    model_ref_repo = AsyncMock()
    model_ref_repo.get_for_org.return_value = MagicMock()

    version_repo = AsyncMock()
    version_repo.next_version_number.return_value = 1

    svc = AgentService(
        agent_repo=agent_repo,
        tool_repo=tool_repo,
        agent_tool_repo=agent_tool_repo,
        model_ref_repo=model_ref_repo,
        version_repo=version_repo,
    )
    return svc, version_repo


@pytest.mark.asyncio
async def test_update_creates_pre_edit_snapshot():
    agent = _make_agent(system_message="original")
    svc, version_repo = _make_service(agent)
    user_id = uuid4()

    await svc.update_agent(
        agent_id=agent.id,
        organization_id=agent.organization_id,
        system_message="updated",
        user_id=user_id,
    )

    version_repo.create_version.assert_awaited_once()
    call_kwargs = version_repo.create_version.call_args.kwargs
    assert call_kwargs["config"]["system_message"] == "original"
    assert call_kwargs["created_by_user_id"] == user_id
    assert call_kwargs["note"] is None


@pytest.mark.asyncio
async def test_version_number_increments_per_agent():
    agent1 = _make_agent()
    agent2 = _make_agent()
    svc1, vr1 = _make_service(agent1)
    svc2, vr2 = _make_service(agent2)

    vr1.next_version_number.return_value = 1
    vr2.next_version_number.return_value = 1

    await svc1.update_agent(agent_id=agent1.id, organization_id=agent1.organization_id)
    await svc2.update_agent(agent_id=agent2.id, organization_id=agent2.organization_id)

    vr1.next_version_number.assert_awaited_with(agent1.id)
    vr2.next_version_number.assert_awaited_with(agent2.id)


@pytest.mark.asyncio
async def test_restore_snapshots_current_then_applies_target():
    agent = _make_agent(system_message="current")
    svc, version_repo = _make_service(agent)
    user_id = uuid4()

    target_version = MagicMock()
    target_version.config = {
        "system_message": "restored",
        "model_ref_id": str(agent.model_ref_id),
        "tool_ids": [],
        "knowledge_base_ids": [],
        "max_iterations": 5,
        "temperature": None,
        "max_tokens": None,
        "guardrail_config": None,
        "pii_config": None,
        "config": {},
    }
    version_repo.get_version.return_value = target_version
    version_repo.next_version_number.return_value = 2

    result = await svc.restore_version(
        agent_id=agent.id,
        organization_id=agent.organization_id,
        version_number=1,
        user_id=user_id,
    )

    assert result is not None
    # Two create_version calls: snapshot-before + initial (from create flow not called here)
    # Only one here: the "before restore" snapshot
    version_repo.create_version.assert_awaited_once()
    note = version_repo.create_version.call_args.kwargs["note"]
    assert "before restore to v1" in note

    svc.agent_repo.update.assert_awaited_once()
    update_kwargs = svc.agent_repo.update.call_args.kwargs
    assert update_kwargs["system_message"] == "restored"
    assert update_kwargs["max_iterations"] == 5


@pytest.mark.asyncio
async def test_restore_resyncs_tools():
    tool_id_1 = str(uuid4())

    at1 = MagicMock()
    at1.id = uuid4()
    at2 = MagicMock()
    at2.id = uuid4()

    agent = _make_agent()
    svc, version_repo = _make_service(agent, agent_tools=[at1, at2])
    user_id = uuid4()

    target_version = MagicMock()
    target_version.config = {
        "system_message": None,
        "model_ref_id": str(agent.model_ref_id),
        "tool_ids": [tool_id_1],
        "knowledge_base_ids": [],
        "max_iterations": 10,
        "temperature": None,
        "max_tokens": None,
        "guardrail_config": None,
        "pii_config": None,
        "config": {},
    }
    version_repo.get_version.return_value = target_version
    version_repo.next_version_number.return_value = 3

    await svc.restore_version(
        agent_id=agent.id,
        organization_id=agent.organization_id,
        version_number=2,
        user_id=user_id,
    )

    # Both old AgentTool rows deleted
    assert svc.agent_tool_repo.delete.await_count == 2
    # New tool added
    svc.agent_tool_repo.add_tool_to_agent.assert_awaited_once()


@pytest.mark.asyncio
async def test_create_agent_writes_v1():
    org_id = uuid4()
    model_ref_id = uuid4()

    agent = MagicMock()
    agent.id = uuid4()
    agent.organization_id = org_id
    agent.system_message = None
    agent.model_ref_id = model_ref_id
    agent.guardrail_config = None
    agent.pii_config = None
    agent.max_iterations = 10
    agent.temperature = None
    agent.max_tokens = None
    agent.config = {}

    agent_repo = AsyncMock()
    agent_repo.create.return_value = agent
    agent_repo.get_with_tools.return_value = agent

    tool_repo = AsyncMock()
    agent_tool_repo = AsyncMock()
    agent_tool_repo.get_by_agent.return_value = []

    model_ref_repo = AsyncMock()
    model_ref_repo.get_for_org.return_value = MagicMock()

    version_repo = AsyncMock()
    version_repo.next_version_number.return_value = 1

    svc = AgentService(
        agent_repo=agent_repo,
        tool_repo=tool_repo,
        agent_tool_repo=agent_tool_repo,
        model_ref_repo=model_ref_repo,
        version_repo=version_repo,
    )

    await svc.create_agent(
        name="Test",
        organization_id=org_id,
        model_ref_id=model_ref_id,
        user_id=uuid4(),
    )

    version_repo.create_version.assert_awaited_once()
    assert version_repo.create_version.call_args.kwargs["note"] == "initial"


def _draft(model_ref_id=None, system_message="drafted"):
    return {
        "system_message": system_message,
        "model_ref_id": str(model_ref_id or uuid4()),
        "tool_ids": [],
        "knowledge_base_ids": [],
        "max_iterations": 7,
    }


@pytest.mark.asyncio
async def test_put_draft_stores_on_agent():
    agent = _make_agent()
    svc, _ = _make_service(agent)
    draft = _draft()

    result = await svc.put_draft(agent.id, agent.organization_id, draft)

    assert result == agent.draft_config
    stored = svc.agent_repo.update.call_args.kwargs["draft_config"]
    assert stored["system_message"] == "drafted"
    assert stored["max_iterations"] == 7


@pytest.mark.asyncio
async def test_put_draft_partial_fills_from_live_config():
    agent = _make_agent(system_message="live")
    agent.pii_config = {"input_action": "redact"}
    agent.guardrail_config = {"blocked_terms": ["x"]}
    agent.max_iterations = 25
    tool_id, kb_id = uuid4(), uuid4()
    tool, kb_tool = MagicMock(), MagicMock()
    tool.name, tool.knowledge_base_id = "plain", None
    tool.organization_id = agent.organization_id
    kb_tool.name, kb_tool.knowledge_base_id = f"kb-rag-{kb_id}", kb_id
    links = [MagicMock(tool_id=tool_id), MagicMock(tool_id=uuid4())]
    svc, _ = _make_service(agent, agent_tools=links)
    svc.tool_repo.get.side_effect = [tool, kb_tool, tool, tool]  # snapshot x2, kb strip, validation

    await svc.put_draft(
        agent.id,
        agent.organization_id,
        {"model_ref_id": str(agent.model_ref_id), "system_message": "drafted"},
    )

    stored = svc.agent_repo.update.call_args.kwargs["draft_config"]
    assert stored["system_message"] == "drafted"
    assert stored["pii_config"] == {"input_action": "redact"}
    assert stored["guardrail_config"] == {"blocked_terms": ["x"]}
    assert stored["max_iterations"] == 25
    assert stored["tool_ids"] == [str(tool_id)]
    assert stored["knowledge_base_ids"] == [str(kb_id)]


@pytest.mark.asyncio
async def test_put_draft_strips_kb_tools_and_null_config():
    agent = _make_agent()
    agent.config = {"live": True}
    plain_id, kb_tool_id = uuid4(), uuid4()
    plain, kb_tool = MagicMock(), MagicMock()
    plain.name, plain.knowledge_base_id = "plain", None
    plain.organization_id = agent.organization_id
    kb_tool.name, kb_tool.knowledge_base_id = "kb-rag-x", uuid4()
    kb_tool.organization_id = agent.organization_id
    svc, _ = _make_service(agent)
    svc.tool_repo.get.side_effect = lambda tid: kb_tool if tid == kb_tool_id else plain

    await svc.put_draft(
        agent.id,
        agent.organization_id,
        {**_draft(agent.model_ref_id), "tool_ids": [str(plain_id), str(kb_tool_id)], "config": None},
    )

    stored = svc.agent_repo.update.call_args.kwargs["draft_config"]
    assert stored["tool_ids"] == [str(plain_id)]
    assert stored["config"] == {"live": True}


@pytest.mark.asyncio
async def test_apply_config_sets_draft_only_fields():
    agent = _make_agent()
    svc, _ = _make_service(agent)

    await svc._apply_config(
        agent.id,
        agent.organization_id,
        {"name": "New", "description": None, "self_querying_enabled": True, "accepted_mime_types": None},
    )

    changes = svc.agent_repo.update.call_args.kwargs
    assert changes == {"name": "New", "self_querying_enabled": True, "accepted_mime_types": None}


@pytest.mark.asyncio
async def test_put_draft_rejects_foreign_model_ref():
    agent = _make_agent()
    svc, _ = _make_service(agent)
    svc.model_ref_repo.get_for_org.return_value = None

    with pytest.raises(ValueError, match="ModelRef"):
        await svc.put_draft(agent.id, agent.organization_id, _draft())
    svc.agent_repo.update.assert_not_awaited()


@pytest.mark.asyncio
async def test_put_draft_rejects_foreign_tool():
    agent = _make_agent()
    svc, _ = _make_service(agent)
    foreign = MagicMock()
    foreign.organization_id = uuid4()
    svc.tool_repo.get.return_value = foreign

    with pytest.raises(ValueError, match="Tool"):
        await svc.put_draft(
            agent.id, agent.organization_id, {**_draft(), "tool_ids": [str(uuid4())]}
        )


@pytest.mark.asyncio
async def test_put_draft_other_org_is_none():
    agent = _make_agent()
    svc, _ = _make_service(agent)
    assert await svc.put_draft(agent.id, uuid4(), _draft()) is None
    assert await svc.get_draft(agent.id, uuid4()) is None


@pytest.mark.asyncio
async def test_ship_applies_draft_records_version_and_clears():
    agent = _make_agent(system_message="live")
    agent.draft_config = _draft(model_ref_id=agent.model_ref_id, system_message="drafted")
    svc, version_repo = _make_service(agent)
    user_id = uuid4()

    result = await svc.ship_draft(agent.id, agent.organization_id, user_id, note="ship it")

    assert result is agent
    notes = [c.kwargs["note"] for c in version_repo.create_version.call_args_list]
    assert notes == ["before shipping draft", "ship it"]
    updates = [c.kwargs for c in svc.agent_repo.update.call_args_list]
    assert any(u.get("system_message") == "drafted" for u in updates)
    assert updates[-1] == {"draft_config": None}


@pytest.mark.asyncio
async def test_ship_without_draft_is_none():
    agent = _make_agent()
    agent.draft_config = None
    svc, version_repo = _make_service(agent)

    assert await svc.ship_draft(agent.id, agent.organization_id, uuid4()) is None
    version_repo.create_version.assert_not_awaited()


@pytest.mark.asyncio
async def test_delete_draft():
    agent = _make_agent()
    agent.draft_config = _draft()
    svc, _ = _make_service(agent)

    assert await svc.delete_draft(agent.id, agent.organization_id) is True
    svc.agent_repo.update.assert_awaited_once_with(agent.id, draft_config=None)

    agent.draft_config = None
    assert await svc.delete_draft(agent.id, agent.organization_id) is False


@pytest.mark.asyncio
async def test_snapshot_includes_name_description_self_querying_and_mime_types():
    agent = _make_agent()
    svc, _ = _make_service(agent)

    snap = await svc.get_live_config(agent.id, agent.organization_id)

    assert (snap["name"], snap["description"], snap["self_querying_enabled"], snap["accepted_mime_types"]) == (
        "Agent", "about", False, ["image/png"],
    )


@pytest.mark.asyncio
async def test_prompt_only_draft_does_not_undo_a_later_rename():
    agent = _make_agent()
    svc, _ = _make_service(agent)
    await svc.put_draft(
        agent.id, agent.organization_id, {"model_ref_id": str(agent.model_ref_id), "system_message": "drafted"}
    )
    stored = svc.agent_repo.update.call_args.kwargs["draft_config"]
    assert not {"name", "description", "self_querying_enabled", "accepted_mime_types"} & stored.keys()

    agent.draft_config = stored
    agent.name = "Renamed"
    svc.agent_repo.update.reset_mock()
    await svc.ship_draft(agent.id, agent.organization_id, uuid4())

    updates = [c.kwargs for c in svc.agent_repo.update.call_args_list]
    assert any(u.get("system_message") == "drafted" for u in updates)
    assert not any("name" in u for u in updates)
