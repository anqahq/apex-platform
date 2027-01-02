"""Unit tests for evaluation service."""

from contextlib import asynccontextmanager
from uuid import uuid4

import pytest

from apex.ml.evaluation.judge import JudgeResult
from apex.runtime import ModelSpec
from apex.services.evaluation_service import EvaluationService


@pytest.fixture
def org_id():
    return uuid4()


@pytest.fixture
def judge_snapshot():
    return {
        "model": "gpt-4o-mini",
        "provider": "openai",
        "prompt_template": "Score: {{ user_message }} {{ agent_response }}",
        "rubric": None,
    }


@pytest.mark.asyncio
async def test_create_run(org_id, judge_snapshot):
    """create_run creates a run with scope and snapshot."""
    created_run = None

    class FakeRunRepo:
        async def create(self, **kwargs):
            nonlocal created_run
            created_run = type("Run", (), {"id": uuid4(), **kwargs})()
            return created_run

        async def get_with_scores(self, id):
            return None

        async def update(self, id, **kwargs):
            pass

    class FakeScoreRepo:
        async def create(self, **kwargs):
            pass

    svc = EvaluationService(
        run_repo=FakeRunRepo(),
        score_repo=FakeScoreRepo(),
        conversation_state_store=None,
    )
    run = await svc.create_run(
        scope_type="single",
        scope_payload={"inline": {"user_message": "Hi", "agent_response": "Hello"}, "conversation_id": str(uuid4())},
        judge_config_snapshot=judge_snapshot,
        organization_id=org_id,
    )
    assert run is not None
    assert created_run is not None
    assert created_run.scope_type == "single"
    assert created_run.status == "pending"
    assert created_run.judge_config_snapshot == judge_snapshot


@pytest.mark.asyncio
async def test_resolve_scope_items_single_inline():
    """resolve_scope_items for single+inline returns one ScopeItem."""
    class FakeRunRepo:
        pass

    class FakeScoreRepo:
        pass

    svc = EvaluationService(
        run_repo=FakeRunRepo(),
        score_repo=FakeScoreRepo(),
        conversation_state_store=None,
    )
    conv_id = uuid4()
    items = await svc.resolve_scope_items(
        "single",
        {
            "conversation_id": str(conv_id),
            "inline": {
                "user_message": "What is 2+2?",
                "agent_response": "4",
                "tool_calls_summary": None,
            },
        },
    )
    assert len(items) == 1
    assert items[0].conversation_id == conv_id
    assert items[0].turn_index == 0
    assert items[0].turn.user_message == "What is 2+2?"
    assert items[0].turn.agent_response == "4"


@pytest.mark.asyncio
async def test_resolve_scope_items_batch_inline():
    """resolve_scope_items for batch with inline items returns multiple ScopeItems."""
    class FakeRunRepo:
        pass

    class FakeScoreRepo:
        pass

    svc = EvaluationService(
        run_repo=FakeRunRepo(),
        score_repo=FakeScoreRepo(),
        conversation_state_store=None,
    )
    c1, c2 = uuid4(), uuid4()
    items = await svc.resolve_scope_items(
        "batch",
        {
            "items": [
                {"conversation_id": str(c1), "inline": {"user_message": "Q1", "agent_response": "A1"}},
                {"conversation_id": str(c2), "inline": {"user_message": "Q2", "agent_response": "A2"}},
            ],
        },
    )
    assert len(items) == 2
    assert items[0].conversation_id == c1 and items[0].turn.agent_response == "A1"
    assert items[1].conversation_id == c2 and items[1].turn.agent_response == "A2"


@pytest.mark.asyncio
async def test_resolve_scope_items_single_ref_loads_from_store():
    """resolve_scope_items for single+ref loads conversation from store."""
    from apex.storage.conversation_state import ConversationState, ConversationStateMetadata

    conv_id = uuid4()
    user_id = uuid4()
    state = ConversationState(
        messages=[
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "Hi there."},
        ],
        metadata=ConversationStateMetadata(
            conversation_id=str(conv_id),
            principal=str(user_id),
            agent_id=str(uuid4()),
            created_at="",
            last_activity_at="",
            message_count=2,
        ),
    )

    class FakeStore:
        async def get(self, uid, cid):
            if uid == str(user_id) and cid == conv_id:
                return state
            return None

    class FakeRunRepo:
        pass

    class FakeScoreRepo:
        pass

    svc = EvaluationService(
        run_repo=FakeRunRepo(),
        score_repo=FakeScoreRepo(),
        conversation_state_store=FakeStore(),
    )
    items = await svc.resolve_scope_items(
        "single",
        {"conversation_id": str(conv_id), "user_id": str(user_id), "turn_index": 0},
    )
    assert len(items) == 1
    assert items[0].turn.user_message == "Hello"
    assert items[0].turn.agent_response == "Hi there."


@pytest.mark.asyncio
async def test_execute_run_not_found():
    """execute_run does nothing when run is not found."""
    class FakeRunRepo:
        async def get_with_scores(self, id):
            return None

    class FakeScoreRepo:
        pass

    svc = EvaluationService(
        run_repo=FakeRunRepo(),
        score_repo=FakeScoreRepo(),
        conversation_state_store=None,
    )
    await svc.execute_run(uuid4())
    # No exception; nothing to do


@pytest.mark.asyncio
async def test_execute_run_skips_non_pending():
    """execute_run skips when run status is not pending."""
    run_id = uuid4()

    class FakeRunRepo:
        async def get_with_scores(self, id):
            r = type("Run", (), {"id": run_id, "status": "completed", "scope_type": "single", "scope_payload": {}, "judge_config_snapshot": {}})()
            return r

    class FakeScoreRepo:
        pass

    svc = EvaluationService(
        run_repo=FakeRunRepo(),
        score_repo=FakeScoreRepo(),
        conversation_state_store=None,
    )
    await svc.execute_run(run_id)
    # No exception; skips


@pytest.mark.asyncio
async def test_execute_run_empty_scope_sets_completed_with_error():
    """execute_run with no scope items marks run completed with error_message."""
    run_id = uuid4()
    updated = {}

    class FakeRunRepo:
        async def get_with_scores(self, id):
            return type("Run", (), {
                "id": run_id,
                "organization_id": uuid4(),
                "agent_id": None,
                "status": "pending",
                "scope_type": "single",
                "scope_payload": {"conversation_id": str(uuid4()), "user_id": str(uuid4())},
                "judge_config_snapshot": {"model": "gpt-4o-mini", "provider": "openai", "prompt_template": "x", "rubric": None},
            })()

        async def claim_pending(self, id):
            return True

        async def update(self, id, **kwargs):
            updated.update(kwargs)

    class FakeStore:
        async def get(self, uid, cid):
            return None

    class FakeScoreRepo:
        pass

    svc = EvaluationService(
        run_repo=FakeRunRepo(),
        score_repo=FakeScoreRepo(),
        conversation_state_store=FakeStore(),
    )
    await svc.execute_run(run_id)
    assert updated.get("status") == "completed"
    assert "No items" in (updated.get("error_message") or "")


@pytest.mark.asyncio
async def test_execute_run_calls_judge_and_persists_scores(judge_snapshot):
    """execute_run runs judge for each item and creates score records."""
    run_id = uuid4()
    conv_id = uuid4()
    runs_seen = []
    scores_created = []

    class FakeRunRepo:
        async def get_with_scores(self, id):
            r = type("Run", (), {
                "id": run_id,
                "organization_id": uuid4(),
                "agent_id": None,
                "status": "pending",
                "target": None,
                "scope_type": "single",
                "scope_payload": {
                    "conversation_id": str(conv_id),
                    "inline": {"user_message": "Q", "agent_response": "A"},
                },
                "judge_config_snapshot": judge_snapshot,
            })()
            return r

        async def claim_pending(self, id):
            runs_seen.append({"status": "running"})
            return True

        async def update(self, id, **kwargs):
            runs_seen.append(kwargs)

    class FakeScoreRepo:
        async def create(self, **kwargs):
            scores_created.append(kwargs)

    async def mock_run_judge(turn, config, *, client=None, runtime=None):
        return JudgeResult(scores={"accuracy": 4}, raw_output="{}", comment=None)

    class FakeRuntime:
        @asynccontextmanager
        async def client(self, spec):
            yield object()

    svc = EvaluationService(
        run_repo=FakeRunRepo(),
        score_repo=FakeScoreRepo(),
        conversation_state_store=None,
        runtime=FakeRuntime(),  # type: ignore[arg-type]
    )
    # Patch run_judge so we don't call real LLM
    import apex.services.evaluation_service as evs
    original = evs.run_judge
    original_create = evs.create_judge_model
    evs.run_judge = mock_run_judge
    evs.create_judge_model = lambda config: ModelSpec(provider="mock", model_id="judge")
    try:
        await svc.execute_run(run_id)
    finally:
        evs.run_judge = original
        evs.create_judge_model = original_create

    assert any(u.get("status") == "running" for u in runs_seen)
    assert any(u.get("status") == "completed" for u in runs_seen)
    assert len(scores_created) == 1
    assert scores_created[0]["run_id"] == run_id
    assert scores_created[0]["conversation_id"] == conv_id
    assert scores_created[0]["scores"] == {"accuracy": 4}


@pytest.mark.asyncio
async def test_execute_run_skips_when_claim_lost():
    """A run another worker already claimed is not judged twice."""
    run_id = uuid4()

    class FakeRunRepo:
        async def get_with_scores(self, id):
            return type("Run", (), {"id": id, "status": "pending"})()

        async def claim_pending(self, id):
            return False

        async def update(self, id, **kwargs):
            raise AssertionError("must not touch a run claimed elsewhere")

    svc = EvaluationService(
        run_repo=FakeRunRepo(), score_repo=object(), conversation_state_store=None  # type: ignore[arg-type]
    )
    await svc.execute_run(run_id)


def _replay_service_fixture(monkeypatch, *, saved, target, replay_fn, agent_id=None):
    """An EvaluationService whose only saved conversation is ``saved``, a scripted replay and judge."""
    from unittest.mock import AsyncMock, MagicMock

    from apex.services import evaluation_service as mod

    judged: list = []

    async def fake_judge(turn, config, client):
        judged.append(turn)
        return JudgeResult(scores={"accuracy": 4}, raw_output="{}")

    @asynccontextmanager
    async def fake_client(_spec):
        yield object()

    monkeypatch.setattr(mod, "run_judge", fake_judge)
    monkeypatch.setattr(mod, "create_judge_model", lambda _c: ModelSpec(provider="mock", model_id="j"))
    monkeypatch.setattr(mod, "guard_model_url", lambda *a, **k: None)

    run_id, org = uuid4(), uuid4()
    run = type("Run", (), {
        "id": run_id, "organization_id": org, "agent_id": agent_id or uuid4(), "status": "pending",
        "scope_type": "batch", "target": target,
        "scope_payload": {"items": [{"saved_conversation_id": str(saved.id)}]},
        "judge_config_snapshot": {"model": "m", "provider": "openai", "prompt_template": "x", "rubric": None},
    })()
    updated: dict = {}
    created: list = []

    class RunRepo:
        async def get_with_scores(self, id):
            return run

        async def claim_pending(self, id):
            return True

        async def update(self, id, **kwargs):
            updated.update(kwargs)

    class ScoreRepo:
        async def create(self, **kwargs):
            created.append(kwargs)

    class SavedRepo:
        async def get_by_id_and_organization(self, id, org_id):
            return saved

    class Runtime:
        client = staticmethod(fake_client)

    replay_service = MagicMock()
    replay_service.resolve_target = AsyncMock(return_value=MagicMock(view="VIEW"))
    replay_service.replay = AsyncMock(side_effect=replay_fn)
    svc = EvaluationService(
        run_repo=RunRepo(), score_repo=ScoreRepo(), saved_conversation_repo=SavedRepo(),
        runtime=Runtime(), replay_service=replay_service,
    )
    return svc, run_id, replay_service, judged, created, updated


def _saved(messages):
    return type("Saved", (), {"id": uuid4(), "conversation_id": uuid4(), "messages": messages})()


@pytest.mark.asyncio
async def test_replay_run_judges_the_new_transcript_and_stores_it(monkeypatch):
    saved = _saved([
        {"role": "user", "content": "q1"}, {"role": "assistant", "content": "old answer"},
        {"role": "user", "content": "q2"}, {"role": "assistant", "content": "old two"},
    ])
    new = [{"role": "user", "content": "q1"}, {"role": "assistant", "content": "NEW answer"}]

    async def replay(run_id, key, view, turns):
        return new

    svc, run_id, replay_service, judged, created, updated = _replay_service_fixture(
        monkeypatch, saved=saved, target="draft", replay_fn=replay
    )
    await svc.execute_run(run_id)

    replay_service.resolve_target.assert_awaited_once()
    assert replay_service.replay.call_args.args[2:] == ("VIEW", ["q1", "q2"])
    assert "NEW answer" in judged[0].full_transcript and "old answer" not in judged[0].full_transcript
    assert created[0]["replayed_messages"] == new
    assert created[0]["saved_conversation_id"] == saved.id
    assert updated["status"] == "completed" and updated["error_message"] is None


@pytest.mark.asyncio
async def test_saved_run_never_replays(monkeypatch):
    saved = _saved([{"role": "user", "content": "q"}, {"role": "assistant", "content": "old"}])
    svc, run_id, replay_service, judged, created, _ = _replay_service_fixture(
        monkeypatch, saved=saved, target=None, replay_fn=None
    )
    await svc.execute_run(run_id)

    replay_service.replay.assert_not_awaited()
    assert "old" in judged[0].full_transcript
    assert created[0]["replayed_messages"] is None


@pytest.mark.asyncio
async def test_failed_replay_item_is_reported_and_not_judged(monkeypatch):
    saved = _saved([{"role": "user", "content": "q"}, {"role": "assistant", "content": "old"}])

    async def replay(*_a):
        raise RuntimeError("model down")

    svc, run_id, _, judged, created, updated = _replay_service_fixture(
        monkeypatch, saved=saved, target="live", replay_fn=replay
    )
    await svc.execute_run(run_id)

    assert judged == [] and created == []
    assert updated["error_message"] == "Agent execution failed. See server logs for details."
    assert updated["status"] == "completed"


@pytest.mark.asyncio
async def test_conversation_without_user_messages_is_reported(monkeypatch):
    saved = _saved([{"role": "assistant", "content": "hello"}])
    svc, run_id, replay_service, _, created, updated = _replay_service_fixture(
        monkeypatch, saved=saved, target="live", replay_fn=None
    )
    await svc.execute_run(run_id)

    replay_service.replay.assert_not_awaited()
    assert created == [] and "no user messages" in updated["error_message"]
