from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from apex.core.exceptions import ValidationError
from apex.services.check_gate import GateResult, GateThresholds
from apex.services.check_service import (
    CHECK_COMPLETED_EVENT,
    CheckReport,
    CheckService,
    check_status,
    completed_event_data,
    thresholds_of,
)
from apex.services.replay_service import last_assistant_text


@pytest.mark.parametrize(
    "statuses, expected",
    [
        (["completed", "completed"], "completed"),
        (["completed", "running"], "running"),
        (["pending", "pending"], "running"),
        (["completed", "failed"], "failed"),
        (["running", "failed"], "failed"),
    ],
)
def test_check_status(statuses, expected):
    assert check_status(statuses) == expected


def test_last_assistant_text():
    messages = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "first"},
        {"role": "user", "content": "more"},
        {"role": "assistant", "content": [{"type": "text", "text": "last"}]},
        {"role": "assistant", "content": ""},
    ]
    assert last_assistant_text(messages) == "last"
    assert last_assistant_text(None) is None
    assert last_assistant_text([{"role": "user", "content": "x"}]) is None


def _check(**kw):
    return SimpleNamespace(
        id=uuid4(),
        organization_id=uuid4(),
        test_suite_id=uuid4(),
        agent_id=uuid4(),
        target="draft",
        target_run_id=uuid4(),
        baseline_run_id=uuid4(),
        thresholds={"max_drop": 0.5, "min_score": None, "max_regressed_items": 2},
        **kw,
    )


def _service(**kw):
    deps = dict(
        check_repo=MagicMock(),
        catalog=MagicMock(),
        resolver=MagicMock(),
        eval_svc=MagicMock(),
        enqueue_run=AsyncMock(),
        webhooks=MagicMock(fire_event=AsyncMock()),
    )
    deps.update(kw)
    return CheckService(**deps), deps


def test_thresholds_round_trip():
    assert thresholds_of(_check()) == GateThresholds(0.5, None, 2)


def _runs(catalog, target_status, baseline_status, check, error=None):
    by_id = {
        check.target_run_id: SimpleNamespace(status=target_status, error_message=error),
        check.baseline_run_id: SimpleNamespace(status=baseline_status, error_message=None),
    }
    catalog.run_repo.get = AsyncMock(side_effect=lambda run_id: by_id.get(run_id))


@pytest.mark.asyncio
async def test_report_while_running_has_no_verdict():
    check = _check()
    svc, deps = _service()
    _runs(deps["catalog"], "completed", "running", check)
    report = await svc.report(check)
    assert (report.status, report.passed, report.gate, report.items) == ("running", None, None, ())


@pytest.mark.asyncio
async def test_report_failed_run_fails_the_check_with_its_error():
    check = _check()
    svc, deps = _service()
    _runs(deps["catalog"], "failed", "completed", check, error="judge unreachable")
    report = await svc.report(check)
    assert (report.status, report.passed, report.error) == ("failed", False, "judge unreachable")


@pytest.mark.asyncio
async def test_report_with_a_deleted_run_fails():
    check = _check()
    svc, deps = _service()
    deps["catalog"].run_repo.get = AsyncMock(return_value=None)
    assert (await svc.report(check)).status == "failed"


def _report(check, status, gate=None, error=None):
    return CheckReport(check, status, error, gate, ())


@pytest.mark.asyncio
async def test_finalize_announces_a_finished_check_once():
    check = _check()
    gate = GateResult(False, 4.0, 3.0, -1.0, (uuid4(),), (), ("Overall score dropped by 1.00",))
    svc, deps = _service()
    deps["check_repo"].list_open_for_run = AsyncMock(return_value=[check])
    deps["check_repo"].claim_completion = AsyncMock(return_value=True)
    svc.report = AsyncMock(return_value=_report(check, "completed", gate))

    await svc.finalize_for_run(uuid4())

    deps["check_repo"].claim_completion.assert_awaited_once_with(check.id, False)
    deps["webhooks"].fire_event.assert_awaited_once()
    kwargs = deps["webhooks"].fire_event.await_args.kwargs
    assert kwargs["event"] == CHECK_COMPLETED_EVENT
    assert kwargs["org_id"] == check.organization_id
    assert kwargs["data"]["passed"] is False and kwargs["data"]["regressed_items"] == 1


@pytest.mark.asyncio
async def test_finalize_skips_unfinished_and_already_claimed_checks():
    check = _check()
    svc, deps = _service()
    deps["check_repo"].list_open_for_run = AsyncMock(return_value=[check])
    deps["check_repo"].claim_completion = AsyncMock(return_value=False)

    svc.report = AsyncMock(return_value=_report(check, "running"))
    await svc.finalize_for_run(uuid4())
    deps["check_repo"].claim_completion.assert_not_awaited()

    svc.report = AsyncMock(return_value=_report(check, "failed", error="x"))
    await svc.finalize_for_run(uuid4())
    deps["check_repo"].claim_completion.assert_awaited_once_with(check.id, False)
    deps["webhooks"].fire_event.assert_not_awaited()


def test_completed_event_data_for_a_failed_check():
    check = _check()
    data = completed_event_data(_report(check, "failed", error="boom"))
    assert data["status"] == "failed" and data["passed"] is False
    assert data["reasons"] == ["boom"] and data["delta"] is None


def _suite(agent_id=None):
    return SimpleNamespace(
        id=uuid4(),
        name="s",
        organization_id=uuid4(),
        agent_id=agent_id,
        saved_conversation_ids=[uuid4()],
    )


@pytest.mark.asyncio
async def test_start_check_replays_target_and_a_fresh_live_baseline_with_one_judge():
    suite = _suite(uuid4())
    last = SimpleNamespace(judge_config_snapshot={"model": "j"}, judge_config_id=uuid4())
    created = []

    async def create_run(**kw):
        run = SimpleNamespace(id=uuid4(), **kw)
        created.append(run)
        return run

    svc, deps = _service()
    deps["catalog"].get_runnable_suite = AsyncMock(return_value=suite)
    deps["catalog"].run_repo.list_by_test_suite = AsyncMock(return_value=[last])
    deps["catalog"].link_run_to_suite = AsyncMock()
    deps["resolver"].resolve = AsyncMock(return_value=SimpleNamespace(version_number=None))
    deps["eval_svc"].create_run = AsyncMock(side_effect=create_run)
    deps["check_repo"].create = AsyncMock(side_effect=lambda **kw: SimpleNamespace(**kw))

    check = await svc.start_check(suite.id, suite.organization_id, "draft", GateThresholds())

    assert [r.target for r in created] == ["draft", "live"]
    assert all(r.judge_config_snapshot == {"model": "j"} for r in created)
    assert (check.target_run_id, check.baseline_run_id) == (created[0].id, created[1].id)
    assert check.thresholds == {"max_drop": 0.3, "min_score": None, "max_regressed_items": None}
    assert deps["enqueue_run"].await_count == 2


@pytest.mark.asyncio
async def test_start_check_with_a_baseline_run_starts_only_the_target():
    suite = _suite(uuid4())
    baseline = SimpleNamespace(
        id=uuid4(), test_suite_id=suite.id, judge_config_snapshot={"model": "b"}, judge_config_id=None
    )
    svc, deps = _service()
    deps["catalog"].get_runnable_suite = AsyncMock(return_value=suite)
    deps["catalog"].get_run = AsyncMock(return_value=baseline)
    deps["catalog"].link_run_to_suite = AsyncMock()
    deps["resolver"].resolve = AsyncMock(return_value=SimpleNamespace(version_number=3))
    deps["eval_svc"].create_run = AsyncMock(return_value=SimpleNamespace(id=uuid4()))
    deps["check_repo"].create = AsyncMock(side_effect=lambda **kw: SimpleNamespace(**kw))

    check = await svc.start_check(
        suite.id, suite.organization_id, "version:3", GateThresholds(), baseline_run_id=baseline.id
    )

    deps["eval_svc"].create_run.assert_awaited_once()
    assert deps["eval_svc"].create_run.await_args.kwargs["judge_config_snapshot"] == {"model": "b"}
    assert check.baseline_run_id == baseline.id


@pytest.mark.asyncio
async def test_start_check_rejects_a_baseline_of_another_suite():
    suite = _suite(uuid4())
    svc, deps = _service()
    deps["catalog"].get_runnable_suite = AsyncMock(return_value=suite)
    deps["catalog"].get_run = AsyncMock(return_value=SimpleNamespace(test_suite_id=uuid4()))
    with pytest.raises(ValidationError, match="not a run of this suite"):
        await svc.start_check(
            suite.id, suite.organization_id, "draft", GateThresholds(), baseline_run_id=uuid4()
        )


@pytest.mark.asyncio
async def test_start_check_without_any_judge_is_a_validation_error():
    suite = _suite(uuid4())
    svc, deps = _service()
    deps["catalog"].get_runnable_suite = AsyncMock(return_value=suite)
    deps["catalog"].run_repo.list_by_test_suite = AsyncMock(return_value=[])
    with pytest.raises(ValidationError, match="No judge"):
        await svc.start_check(suite.id, suite.organization_id, "draft", GateThresholds())
    deps["check_repo"].create.assert_not_called()


@pytest.mark.asyncio
async def test_run_on_change_starts_a_check_for_drafts_and_a_run_for_knowledge():
    svc, _ = _service()
    svc.start_check = AsyncMock()
    svc.start_suite_run = AsyncMock()
    suite_id, org_id = uuid4(), uuid4()
    await svc.run_on_change(suite_id, org_id, "draft", True)
    svc.start_check.assert_awaited_once_with(suite_id, org_id, "draft", GateThresholds())
    await svc.run_on_change(suite_id, org_id, "live", False)
    svc.start_suite_run.assert_awaited_once_with(suite_id, org_id, "live")


def test_errored_items_carry_the_error_of_the_run_that_lacks_the_score():
    svc, _ = _service()
    check = _check()
    lost_new, lost_base, fine = uuid4(), uuid4(), uuid4()
    rows = [
        SimpleNamespace(saved_conversation_id=lost_new, label="a", baseline=0.9, new=None),
        SimpleNamespace(saved_conversation_id=lost_base, label="b", baseline=None, new=0.9),
        SimpleNamespace(saved_conversation_id=fine, label="c", baseline=0.9, new=0.9),
    ]
    gate = SimpleNamespace(regressed=(), errored_items=(lost_new, lost_base))

    items = svc._items(check, rows, gate, {}, ("target boom", "baseline boom"))

    assert [i.error for i in items] == ["target boom", "baseline boom", None]
