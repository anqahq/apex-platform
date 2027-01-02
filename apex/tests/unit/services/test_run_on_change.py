from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from apex.services import run_on_change as module
from apex.services.run_on_change import RunOnChange


def _service(suites, agent_ids=()):
    suite_repo, tool_repo = MagicMock(), MagicMock()
    suite_repo.list_run_on_change = AsyncMock(return_value=suites)
    tool_repo.agent_ids_using_knowledge_base = AsyncMock(return_value=list(agent_ids))
    return RunOnChange(suite_repo, tool_repo, MagicMock()), suite_repo, tool_repo


@pytest.mark.asyncio
async def test_saved_draft_queues_a_check_per_run_on_change_suite():
    suites = [SimpleNamespace(id=uuid4()), SimpleNamespace(id=uuid4())]
    svc, suite_repo, _ = _service(suites)
    agent_id, org_id = uuid4(), uuid4()
    with patch.object(module, "enqueue_suite_run", AsyncMock()) as enqueue:
        await svc.draft_saved(agent_id, org_id)
    suite_repo.list_run_on_change.assert_awaited_once_with([agent_id], org_id)
    assert [c.args[1:] for c in enqueue.await_args_list] == [
        (s.id, org_id, "draft") for s in suites
    ]
    assert all(c.kwargs == {"check": True} for c in enqueue.await_args_list)


@pytest.mark.asyncio
async def test_knowledge_change_queues_live_runs_for_the_agents_using_it():
    suite = SimpleNamespace(id=uuid4())
    agent_ids = [uuid4()]
    svc, suite_repo, tool_repo = _service([suite], agent_ids)
    kb_id, org_id = uuid4(), uuid4()
    with patch.object(module, "enqueue_suite_run", AsyncMock()) as enqueue:
        await svc.knowledge_changed(kb_id, org_id)
    tool_repo.agent_ids_using_knowledge_base.assert_awaited_once_with(kb_id)
    suite_repo.list_run_on_change.assert_awaited_once_with(agent_ids, org_id)
    enqueue.assert_awaited_once()
    assert enqueue.await_args.args[1:] == (suite.id, org_id, "live")
    assert enqueue.await_args.kwargs == {"check": False}


@pytest.mark.asyncio
async def test_enqueue_suite_run_is_debounced_by_a_dedupe_key():
    from apex.jobs import enqueue as jobs_enqueue

    suite_id, org_id = uuid4(), uuid4()
    repo = MagicMock(enqueue=AsyncMock())
    with patch.object(jobs_enqueue, "JobRepository", return_value=repo):
        await jobs_enqueue.enqueue_suite_run(MagicMock(), suite_id, org_id, "draft", True)
        await jobs_enqueue.enqueue_suite_run(MagicMock(), suite_id, org_id, "draft", True)
        await jobs_enqueue.enqueue_suite_run(MagicMock(), suite_id, org_id, "live", False)
    (first, second, third) = repo.enqueue.await_args_list
    assert first.kwargs["dedupe_key"] == second.kwargs["dedupe_key"]
    assert third.kwargs["dedupe_key"] != first.kwargs["dedupe_key"]
    assert first.args == (jobs_enqueue.SUITE_RUN, {
        "suite_id": str(suite_id), "organization_id": str(org_id), "target": "draft", "check": True,
    })
    assert first.kwargs["run_after"] is not None and first.kwargs["max_attempts"] == 1
