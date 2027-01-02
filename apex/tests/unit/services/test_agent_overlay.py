"""Agent overlay: a config laid over an agent as a detached view, and target parsing."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from apex.core.exceptions import NotFoundError, ValidationError
from apex.services.agent_overlay import (
    AgentConfigResolver,
    kb_tool,
    overlay_config,
    parse_target,
    view_of,
)


def _agent(org_id=None):
    agent = MagicMock()
    agent.id, agent.name = uuid4(), "A"
    agent.organization_id = org_id or uuid4()
    agent.model_ref = MagicMock(name="live_ref")
    live_tool = MagicMock()
    agent.agent_tools = [MagicMock(tool=live_tool)]
    agent.system_message = "live"
    agent.temperature, agent.max_tokens, agent.max_iterations = 0.2, 100, 10
    agent.guardrail_config = {"blocked_terms": ["x"]}
    agent.pii_config = {"input_action": "redact"}
    agent.config = {}
    agent.accepted_mime_types = None
    agent.self_querying_enabled = False
    agent.draft_config = None
    return agent


@pytest.mark.parametrize(
    "raw,kind,version",
    [("live", "live", None), ("draft", "draft", None), ("version:3", "version", 3)],
)
def test_parse_target(raw, kind, version):
    parsed = parse_target(raw)
    assert (parsed.kind, parsed.version) == (kind, version)


@pytest.mark.parametrize("raw", ["saved", "version:", "version:0", "version:x", "Live", ""])
def test_parse_target_rejects(raw):
    with pytest.raises(ValueError):
        parse_target(raw)


def test_overlay_applies_sent_keys_and_keeps_the_rest():
    agent = _agent()
    view = overlay_config(agent, {"system_message": "drafted", "max_iterations": 3})

    assert view.system_message == "drafted"
    assert view.max_iterations == 3
    assert view.temperature == 0.2
    assert view.pii_config == {"input_action": "redact"}
    assert view.agent_tools == view_of(agent).agent_tools


def test_overlay_leaves_the_agent_unchanged():
    agent = _agent()
    before = (agent.system_message, agent.max_iterations, list(agent.agent_tools), agent.model_ref)

    overlay_config(
        agent,
        {"system_message": "x", "max_iterations": 1, "tool_ids": []},
        model_ref=MagicMock(),
        tools=[],
    )

    assert (agent.system_message, agent.max_iterations, list(agent.agent_tools), agent.model_ref) == before


def test_overlay_tool_lists_replace_every_tool():
    agent = _agent()
    tool = MagicMock()

    view = overlay_config(agent, {"tool_ids": [str(uuid4())]}, tools=[tool])

    assert [link.tool for link in view.agent_tools] == [tool]
    assert overlay_config(agent, {"system_message": "y"}).agent_tools == view_of(agent).agent_tools


def test_overlay_model_ref_replaces_the_live_one():
    agent = _agent()
    ref = MagicMock()
    assert overlay_config(agent, {}, model_ref=ref).model_ref is ref
    assert overlay_config(agent, {}).model_ref is agent.model_ref


def test_kb_tool_is_in_memory_rag_tool():
    kb_id, org_id = uuid4(), uuid4()
    tool = kb_tool(kb_id, "Policies", org_id)
    assert (tool.name, tool.tool_type, tool.knowledge_base_id) == (f"kb-rag-{kb_id}", "rag", kb_id)
    assert tool.description == "Search Policies"


def _resolver(agent):
    agent_repo = AsyncMock()
    agent_repo.get_with_tools.return_value = agent
    model_ref_repo = AsyncMock()
    tool_repo = AsyncMock()
    tool_repo.get_many_for_org.return_value = []
    tool_repo.get_by_name.return_value = None
    version_repo = AsyncMock()
    return AgentConfigResolver(agent_repo, model_ref_repo, tool_repo, version_repo)


async def test_resolve_live_is_the_live_config():
    agent = _agent()
    resolved = await _resolver(agent).resolve(agent.id, agent.organization_id, "live")
    assert resolved.view.system_message == "live"
    assert resolved.version_number is None


async def test_resolve_draft_overlays_draft_config():
    agent = _agent()
    ref = MagicMock()
    agent.draft_config = {"system_message": "drafted", "model_ref_id": str(uuid4()), "tool_ids": []}
    resolver = _resolver(agent)
    resolver.model_ref_repo.get_for_org.return_value = ref

    resolved = await resolver.resolve(agent.id, agent.organization_id, "draft")

    assert resolved.view.system_message == "drafted"
    assert resolved.view.model_ref is ref
    assert resolved.view.agent_tools == ()
    assert agent.system_message == "live"


async def test_resolve_draft_without_draft_is_rejected():
    agent = _agent()
    with pytest.raises(ValidationError, match="no draft"):
        await _resolver(agent).resolve(agent.id, agent.organization_id, "draft")


async def test_resolve_version_reports_its_number():
    agent = _agent()
    resolver = _resolver(agent)
    resolver.version_repo.get_version.return_value = MagicMock(config={"system_message": "v2 text"})

    resolved = await resolver.resolve(agent.id, agent.organization_id, "version:2")

    assert resolved.version_number == 2
    assert resolved.view.system_message == "v2 text"


async def test_resolve_missing_version_and_other_org():
    agent = _agent()
    resolver = _resolver(agent)
    resolver.version_repo.get_version.return_value = None
    with pytest.raises(NotFoundError):
        await resolver.resolve(agent.id, agent.organization_id, "version:9")
    with pytest.raises(NotFoundError):
        await resolver.resolve(agent.id, uuid4(), "live")


async def test_resolve_knowledge_bases_become_in_memory_tools():
    agent = _agent()
    kb_id = uuid4()
    agent.draft_config = {"knowledge_base_ids": [str(kb_id)]}
    resolver = _resolver(agent)
    kb = MagicMock(id=kb_id)
    kb.name = "Policies"
    resolver.tool_repo.get_org_knowledge_base.return_value = kb

    resolved = await resolver.resolve(agent.id, agent.organization_id, "draft")

    (link,) = resolved.view.agent_tools
    assert link.tool.name == f"kb-rag-{kb_id}"
    assert link.tool.knowledge_base_id == kb_id


async def test_resolve_knowledge_base_reuses_the_stored_rag_tool():
    """An unchanged draft behaves like live: rag_k / template / description come from the row."""
    agent = _agent()
    kb_id = uuid4()
    agent.draft_config = {"knowledge_base_ids": [str(kb_id)]}
    resolver = _resolver(agent)
    resolver.tool_repo.get_org_knowledge_base.return_value = MagicMock(id=kb_id)
    stored = MagicMock(name="stored")
    resolver.tool_repo.get_by_name.return_value = stored

    resolved = await resolver.resolve(agent.id, agent.organization_id, "draft")

    (link,) = resolved.view.agent_tools
    assert link.tool is stored
    resolver.tool_repo.get_by_name.assert_awaited_once_with(f"kb-rag-{kb_id}", agent.organization_id)


def test_overlay_applies_draft_only_fields():
    agent = _agent()

    view = overlay_config(
        agent,
        {"name": "Renamed", "self_querying_enabled": True, "accepted_mime_types": ["image/png"], "description": None},
    )

    assert (view.name, view.self_querying_enabled, view.accepted_mime_types) == ("Renamed", True, ["image/png"])


def test_overlay_ignores_null_name_and_self_querying():
    agent = _agent()

    view = overlay_config(agent, {"name": None, "self_querying_enabled": None})

    assert (view.name, view.self_querying_enabled) == ("A", False)
