"""ManifestService with mocked repositories: a manifest never wipes what it omits."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from apex.core.exceptions import ConflictError, UnprocessableError
from apex.manifest import Manifest
from apex.services.manifest_service import ManifestService

ORG = uuid4()


def _service(existing):
    agents = AsyncMock()
    agents.ship_draft.return_value = existing
    agent_repo = AsyncMock()
    agent_repo.get_by_name.return_value = existing
    model_ref_repo = AsyncMock()
    model_ref_repo.list_all_for_org.return_value = []
    tool_repo = AsyncMock()
    tool_repo.list_for_org.return_value = []
    tool_repo.list_knowledge_bases.return_value = []
    suite_repo = AsyncMock()
    suite_repo.list_for_agent.return_value = []
    saved_repo = AsyncMock()
    saved_repo.get_many_for_org.return_value = []
    saved_repo.create.return_value = MagicMock(id=uuid4())
    suite_repo.create.return_value = MagicMock(id=uuid4())
    service = ManifestService(
        agents, agent_repo, tool_repo, model_ref_repo, AsyncMock(), saved_repo, suite_repo
    )
    return service, agents, saved_repo


def _manifest(**extra) -> Manifest:
    return Manifest.model_validate({"version": 1, "agent": {"name": "a", "instructions": "new"}, **extra})


@pytest.mark.asyncio
async def test_draft_mode_sends_only_the_keys_the_manifest_sets():
    existing = MagicMock(id=uuid4(), model_ref_id=uuid4())
    service, agents, _ = _service(existing)

    result = await service.apply(ORG, uuid4(), _manifest(), "draft")

    agents.put_draft.assert_awaited_once_with(existing.id, ORG, {"system_message": "new"})
    agents.ship_draft.assert_not_awaited()
    assert result.draft and not result.shipped and not result.created


@pytest.mark.asyncio
async def test_ship_mode_writes_the_draft_then_ships_it():
    existing = MagicMock(id=uuid4(), model_ref_id=uuid4())
    service, agents, _ = _service(existing)

    result = await service.apply(ORG, None, _manifest(), "ship")

    agents.put_draft.assert_awaited_once()
    agents.ship_draft.assert_awaited_once()
    assert result.shipped


@pytest.mark.asyncio
async def test_draft_mode_on_a_missing_agent_creates_it_and_stores_the_same_draft():
    service, agents, _ = _service(None)
    created = MagicMock(id=uuid4())
    agents.create_agent.return_value = created
    service._default_model_ref = AsyncMock(return_value=uuid4())

    result = await service.apply(ORG, None, _manifest(), "draft")

    agents.put_draft.assert_awaited_once_with(created.id, ORG, {"system_message": "new"})
    assert result.created and result.draft and not result.shipped


@pytest.mark.asyncio
async def test_create_mode_refuses_an_existing_agent():
    service, agents, _ = _service(MagicMock(id=uuid4()))
    with pytest.raises(ConflictError):
        await service.apply(ORG, None, _manifest(), "create")
    agents.put_draft.assert_not_awaited()


@pytest.mark.asyncio
async def test_unknown_names_fail_before_anything_is_written():
    service, agents, _ = _service(MagicMock(id=uuid4()))
    manifest = Manifest.model_validate(
        {"version": 1, "agent": {"name": "a", "tools": ["ghost"], "knowledge": ["void"]}}
    )
    with pytest.raises(UnprocessableError) as err:
        await service.apply(ORG, None, manifest, "draft")
    assert "ghost" in err.value.message and "void" in err.value.message
    agents.put_draft.assert_not_awaited()


@pytest.mark.asyncio
async def test_suite_cases_are_stored_as_user_turns_only():
    existing = MagicMock(id=uuid4(), model_ref_id=uuid4())
    service, _, saved_repo = _service(existing)
    manifest = _manifest(
        suites=[{"name": "s", "cases": [{"name": "c", "turns": ["q1", "q2"]}]}]
    )

    await service.apply(ORG, None, manifest, "draft")

    messages = saved_repo.create.call_args.kwargs["messages"]
    assert messages == [{"role": "user", "content": "q1"}, {"role": "user", "content": "q2"}]


def _saved(messages):
    saved = MagicMock(id=uuid4(), messages=messages)
    saved.label = "c"
    return saved


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "current, overwritten",
    [
        ([{"role": "user", "content": "old"}], True),
        ([{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}], False),
        (
            [
                {"role": "user", "content": "q"},
                {"role": "assistant", "content": "ref", "reference": True},
            ],
            True,
        ),
    ],
)
async def test_same_named_case_only_overwrites_manifest_made_conversations(current, overwritten):
    existing = MagicMock(id=uuid4(), model_ref_id=uuid4())
    service, _, saved_repo = _service(existing)
    saved = _saved(current)
    service.suite_repo.list_for_agent.return_value = [
        MagicMock(saved_conversation_ids=[str(saved.id)])
    ]
    service.suite_repo.list_for_agent.return_value[0].name = "s"
    saved_repo.get_many_for_org.return_value = [saved]
    manifest = _manifest(suites=[{"name": "s", "cases": [{"name": "c", "turns": ["new"]}]}])

    await service.apply(ORG, None, manifest, "draft")

    assert saved_repo.update.await_count == int(overwritten)
    assert saved_repo.create.await_count == int(not overwritten)
    if not overwritten:
        assert saved.messages == current


@pytest.mark.asyncio
async def test_export_of_unexportable_names_is_422_not_500():
    agent = MagicMock(id=uuid4(), organization_id=ORG)
    agent.name = "a"
    service, agents, saved_repo = _service(agent)
    service.agent_repo.get.return_value = agent
    agents.get_live_config.return_value = {"system_message": "x"}
    suite = MagicMock(saved_conversation_ids=[str(uuid4()), str(uuid4())], run_on_change=None)
    suite.name = "s"
    service.suite_repo.list_for_agent.return_value = [suite]
    same = [_saved([{"role": "user", "content": "q"}]) for _ in range(2)]
    saved_repo.get_many_for_org.return_value = same
    for s in same:
        s.label = "dup"

    with pytest.raises(UnprocessableError, match="cannot be exported"):
        await service.export(ORG, agent.id)


def _named(id_, name):
    item = MagicMock(id=id_)
    item.name = name
    return item


@pytest.mark.asyncio
async def test_export_includes_the_model_even_when_names_repeat_and_the_only_judge():
    agent = MagicMock(id=uuid4(), organization_id=ORG, draft_config=None)
    agent.name = "a"
    service, agents, _ = _service(agent)
    service.agent_repo.get.return_value = agent
    older, newer = uuid4(), uuid4()
    service.model_ref_repo.list_all_for_org.return_value = [_named(older, "gpt"), _named(newer, "gpt")]
    agents.get_live_config.return_value = {"system_message": "x", "model_ref_id": str(newer)}
    judge = MagicMock(rubric={"accuracy": "1-5"}, prompt_template="p")
    judge.name = "quality"
    service.judge_repo.get_by_organization.return_value = [judge]
    service.judge_repo.get_by_name.return_value = judge

    manifest = await service.export(ORG, agent.id)

    assert manifest.agent.model == "gpt"
    assert manifest.judge is not None and manifest.judge.name == "quality"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["a\x00b", "a\ud800b"])
async def test_preflight_create_rejects_unstorable_names_before_any_lookup(name):
    service, agents, _ = _service(None)
    manifest = Manifest.model_validate({"version": 1, "agent": {"name": name}})
    with pytest.raises(UnprocessableError):
        await service.preflight_create(ORG, manifest, set())
    service.agent_repo.get_by_name.assert_not_awaited()
