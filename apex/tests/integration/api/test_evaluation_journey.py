"""Contract: judge config -> evaluation run over a saved conversation -> job handler -> scores -> human review."""

import json
import os
import uuid

import fakeredis.aioredis as fakeredis
import pytest
import pytest_asyncio
from httpx import AsyncClient

from tests.integration.api.conftest import OrgWithAgent, create_org_with_agent

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)

JUDGE_SCORES = {"accuracy": 4, "tone": 5}
JUDGE_REPLY = json.dumps({"scores": JUDGE_SCORES, "comment": "ok"})


@pytest_asyncio.fixture
async def redis(monkeypatch):
    """In-memory Redis and conversation state store on the app; no server needed."""
    from apex.api.main import app
    from apex.storage.conversation_state_store import MemoryConversationStateStore

    client = fakeredis.FakeRedis(decode_responses=True)
    store = MemoryConversationStateStore()
    monkeypatch.setattr(app.state, "redis", client, raising=False)
    monkeypatch.setattr(app.state, "conversation_state_store", store, raising=False)
    yield client
    await client.aclose()


@pytest.fixture(autouse=True)
def _scripted_judge(monkeypatch):
    """The judge snapshot carries no ModelRef config, so script the judge model's reply here."""
    from apex.services import evaluation_service
    from apex.runtime import ModelSpec

    monkeypatch.setattr(
        evaluation_service,
        "create_judge_model",
        lambda _config: ModelSpec(
            provider="mock", model_id="judge", config={"replies": [JUDGE_REPLY]}
        ),
    )


async def _judge_config(client: AsyncClient, org: OrgWithAgent) -> str:
    resp = await client.post(
        "/api/v1/evaluation/judge-configs",
        headers=org.headers,
        json={
            "name": "e2-judge",
            "prompt_template": "Rate: {{ full_transcript }} {{ rubric }}",
            "rubric": {"accuracy": "1-5", "tone": "1-5"},
            "model_ref_id": org.model_ref_id,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _saved_conversation(client: AsyncClient, org: OrgWithAgent) -> str:
    conversation_id = str(uuid.uuid4())
    chat = await client.post(
        f"/api/v1/agents/{org.agent_id}/chat",
        headers=org.headers,
        json={"message": "hi", "conversation_id": conversation_id},
    )
    assert chat.status_code == 200, chat.text
    saved = await client.post(
        "/api/v1/evaluation/saved-conversations",
        headers=org.headers,
        json={"conversation_id": conversation_id, "label": "e2", "agent_id": org.agent_id},
    )
    assert saved.status_code == 201, saved.text
    return saved.json()["id"]


@pytest.mark.asyncio
async def test_evaluation_journey(client: AsyncClient, redis):
    from sqlalchemy import select

    from apex.core.config import settings
    from apex.core.database import AsyncSessionLocal
    from apex.jobs.context import JobContext
    from apex.jobs.handlers import build_default_handlers
    from apex.models.job import Job
    from apex.runtime.factory import build_runtime

    org = await create_org_with_agent(client)
    config_id = await _judge_config(client, org)
    saved_id = await _saved_conversation(client, org)

    created = await client.post(
        "/api/v1/evaluation/runs",
        headers=org.headers,
        json={
            "name": "e2-run",
            "scope_type": "conversation",
            "scope_payload": {"saved_conversation_id": saved_id},
            "judge_config_id": config_id,
            "agent_id": org.agent_id,
        },
    )
    assert created.status_code == 201, created.text
    run_id = created.json()["run_id"]

    pending = await client.get(f"/api/v1/evaluation/runs/{run_id}", headers=org.headers)
    assert pending.json()["status"] == "pending"
    assert pending.json()["score_count"] == 0

    async with AsyncSessionLocal() as session:
        job = (
            await session.execute(
                select(Job).where(Job.type == "evaluation_run", Job.payload["run_id"].astext == run_id)
            )
        ).scalar_one()
        assert job.status == "queued"
        payload = dict(job.payload)

    async def _extend_lease() -> None:
        return None

    ctx = JobContext(AsyncSessionLocal, settings, 1, build_runtime, _extend_lease)
    await build_default_handlers(redis)["evaluation_run"](payload, ctx)

    done = await client.get(f"/api/v1/evaluation/runs/{run_id}", headers=org.headers)
    assert done.json()["status"] == "completed", done.text
    assert done.json()["error_message"] is None
    assert done.json()["score_count"] == 1

    listed = await client.get(f"/api/v1/evaluation/runs/{run_id}/scores", headers=org.headers)
    assert listed.status_code == 200, listed.text
    (score,) = listed.json()["items"]
    assert score["scores"] == JUDGE_SCORES
    assert score["saved_conversation_id"] == saved_id
    assert score["human_score"] is None

    review = await client.post(
        f"/api/v1/evaluation/runs/{run_id}/scores/{score['id']}/human",
        headers=org.headers,
        json={"score": 3.5, "comment": "mostly fine"},
    )
    assert review.status_code == 200, review.text
    assert review.json()["human_score"] == 3.5
    assert review.json()["human_comment"] == "mostly fine"
    assert review.json()["human_reviewed_at"] is not None

    again = await client.get(f"/api/v1/evaluation/runs/{run_id}/scores", headers=org.headers)
    assert again.json()["items"][0]["human_score"] == 3.5


@pytest.mark.asyncio
async def test_human_review_of_unknown_score_is_404(client: AsyncClient, redis):
    org = await create_org_with_agent(client)
    config_id = await _judge_config(client, org)
    saved_id = await _saved_conversation(client, org)
    created = await client.post(
        "/api/v1/evaluation/runs",
        headers=org.headers,
        json={
            "scope_type": "conversation",
            "scope_payload": {"saved_conversation_id": saved_id},
            "judge_config_id": config_id,
        },
    )
    run_id = created.json()["run_id"]
    resp = await client.post(
        f"/api/v1/evaluation/runs/{run_id}/scores/{uuid.uuid4()}/human",
        headers=org.headers,
        json={"score": 1},
    )
    assert resp.status_code == 404


async def _run_evaluation_job(run_id: str, redis) -> None:
    from sqlalchemy import select

    from apex.core.config import settings
    from apex.core.database import AsyncSessionLocal
    from apex.jobs.context import JobContext
    from apex.jobs.handlers import build_default_handlers
    from apex.models.job import Job
    from apex.runtime.factory import build_runtime

    async with AsyncSessionLocal() as session:
        job = (
            await session.execute(
                select(Job).where(Job.type == "evaluation_run", Job.payload["run_id"].astext == run_id)
            )
        ).scalar_one()
        payload = dict(job.payload)

    async def _extend_lease() -> None:
        return None

    ctx = JobContext(AsyncSessionLocal, settings, 1, build_runtime, _extend_lease)
    await build_default_handlers(redis)["evaluation_run"](payload, ctx)


async def _suite_run(client: AsyncClient, org: OrgWithAgent, suite_id: str, judge_id: str, target: str) -> str:
    resp = await client.post(
        f"/api/v1/evaluation/test-suites/{suite_id}/run",
        headers=org.headers,
        json={"judge_config_id": judge_id, "target": target},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["run_id"]


async def _scores(client: AsyncClient, org: OrgWithAgent, run_id: str) -> list[dict]:
    resp = await client.get(f"/api/v1/evaluation/runs/{run_id}/scores", headers=org.headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


def _assistant_texts(messages: list[dict]) -> list[str]:
    return [m["content"] for m in messages if m["role"] == "assistant"]


@pytest.mark.asyncio
async def test_suite_run_replays_draft_live_and_version(client: AsyncClient, redis):
    org = await create_org_with_agent(client, replies=["Live answer."])
    agent_url = f"/api/v1/agents/{org.agent_id}"
    judge_id = await _judge_config(client, org)
    saved_id = await _saved_conversation(client, org)
    suite = await client.post(
        "/api/v1/evaluation/test-suites",
        headers=org.headers,
        json={"name": "replay", "agent_id": org.agent_id, "saved_conversation_ids": [saved_id]},
    )
    assert suite.status_code == 201, suite.text
    suite_id = suite.json()["id"]

    draft_ref = await client.post(
        "/api/v1/model-refs",
        headers=org.headers,
        json={
            "name": "draft-model",
            "runtime_id": "mock",
            "connection_id": org.connection_id,
            "config": {"replies": ["Draft answer."]},
        },
    )
    assert draft_ref.status_code == 201, draft_ref.text
    put = await client.put(
        f"{agent_url}/draft",
        headers=org.headers,
        json={"model_ref_id": draft_ref.json()["id"]},
    )
    assert put.status_code == 200, put.text

    run_id = await _suite_run(client, org, suite_id, judge_id, "draft")
    await _run_evaluation_job(run_id, redis)
    detail = (await client.get(f"/api/v1/evaluation/runs/{run_id}", headers=org.headers)).json()
    assert detail["status"] == "completed" and detail["error_message"] is None
    assert detail["target"] == "draft"
    (score,) = await _scores(client, org, run_id)
    assert _assistant_texts(score["replayed_messages"]) == ["Draft answer."]

    # the live agent and the draft are untouched by the replay
    agent = (await client.get(agent_url, headers=org.headers)).json()
    assert agent["model_ref_id"] == org.model_ref_id
    assert (await client.get(f"{agent_url}/draft", headers=org.headers)).status_code == 200

    run_id = await _suite_run(client, org, suite_id, judge_id, "live")
    await _run_evaluation_job(run_id, redis)
    (score,) = await _scores(client, org, run_id)
    assert _assistant_texts(score["replayed_messages"]) == ["Live answer."]

    run_id = await _suite_run(client, org, suite_id, judge_id, "version:1")
    await _run_evaluation_job(run_id, redis)
    detail = (await client.get(f"/api/v1/evaluation/runs/{run_id}", headers=org.headers)).json()
    assert detail["target"] == "version:1" and detail["agent_version_number"] == 1
    (score,) = await _scores(client, org, run_id)
    assert _assistant_texts(score["replayed_messages"]) == ["Live answer."]

    run_id = await _suite_run(client, org, suite_id, judge_id, "saved")
    await _run_evaluation_job(run_id, redis)
    (score,) = await _scores(client, org, run_id)
    assert score["replayed_messages"] is None

    summary = (await client.get("/api/v1/monitoring/summary", headers=org.headers)).json()
    with_replay = (
        await client.get("/api/v1/monitoring/summary?include_replay=true", headers=org.headers)
    ).json()
    assert summary["total_requests"] == 1
    assert with_replay["total_requests"] == 4


@pytest.mark.asyncio
async def test_suite_run_target_is_validated(client: AsyncClient, redis):
    org = await create_org_with_agent(client)
    judge_id = await _judge_config(client, org)
    saved_id = await _saved_conversation(client, org)
    suite = (
        await client.post(
            "/api/v1/evaluation/test-suites",
            headers=org.headers,
            json={"name": "v", "agent_id": org.agent_id, "saved_conversation_ids": [saved_id]},
        )
    ).json()
    url = f"/api/v1/evaluation/test-suites/{suite['id']}/run"
    body = {"judge_config_id": judge_id}

    assert (await client.post(url, headers=org.headers, json={**body, "target": "nope"})).status_code == 422
    assert (await client.post(url, headers=org.headers, json={**body, "target": "draft"})).status_code == 400
    assert (await client.post(url, headers=org.headers, json={**body, "target": "version:9"})).status_code == 404


async def _suite(client: AsyncClient, org: OrgWithAgent, saved_id: str, **extra) -> str:
    resp = await client.post(
        "/api/v1/evaluation/test-suites",
        headers=org.headers,
        json={
            "name": "gate",
            "agent_id": org.agent_id,
            "saved_conversation_ids": [saved_id],
            **extra,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _draft_with_answer(client: AsyncClient, org: OrgWithAgent, answer: str) -> None:
    ref = await client.post(
        "/api/v1/model-refs",
        headers=org.headers,
        json={
            "name": f"draft-{uuid.uuid4().hex[:6]}",
            "runtime_id": "mock",
            "connection_id": org.connection_id,
            "config": {"replies": [answer]},
        },
    )
    assert ref.status_code == 201, ref.text
    put = await client.put(
        f"/api/v1/agents/{org.agent_id}/draft",
        headers=org.headers,
        json={"model_ref_id": ref.json()["id"]},
    )
    assert put.status_code == 200, put.text


@pytest.mark.asyncio
async def test_check_fails_a_worse_draft_and_passes_an_equal_one(
    client: AsyncClient, redis, monkeypatch
):
    from apex.runtime import ModelSpec
    from apex.services import evaluation_service

    org = await create_org_with_agent(client, replies=["Live answer."])
    judge_id = await _judge_config(client, org)
    suite_id = await _suite(client, org, await _saved_conversation(client, org))
    await _draft_with_answer(client, org, "Draft answer.")
    first = await _suite_run(client, org, suite_id, judge_id, "live")  # a judge to reuse
    await _run_evaluation_job(first, redis)

    # the judge scores the baseline run high and the target run low: call order is the job order
    replies = iter(
        json.dumps({"scores": {"accuracy": s, "tone": s}, "comment": "x"}) for s in (5, 2, 5, 2)
    )
    monkeypatch.setattr(
        evaluation_service,
        "create_judge_model",
        lambda _config: ModelSpec(
            provider="mock", model_id="judge", config={"replies": [next(replies)]}
        ),
    )

    url = f"/api/v1/evaluation/test-suites/{suite_id}/check"
    resp = await client.post(url, headers=org.headers, json={"target": "draft"})
    assert resp.status_code == 201, resp.text
    created = resp.json()
    check_url = f"/api/v1/evaluation/checks/{created['check_id']}"

    running = (await client.get(check_url, headers=org.headers)).json()
    assert running["status"] == "running" and running["passed"] is None

    await _run_evaluation_job(created["baseline_run_id"], redis)
    await _run_evaluation_job(created["target_run_id"], redis)
    report = (await client.get(check_url, headers=org.headers)).json()
    assert report["status"] == "completed" and report["passed"] is False
    assert (report["baseline_overall"], report["new_overall"], report["delta"]) == (5.0, 2.0, -3.0)
    (item,) = report["items"]
    assert item["regressed"] and report["regressed_items"] == [item]
    assert (item["baseline_answer"], item["new_answer"]) == ("Live answer.", "Draft answer.")

    # a generous threshold lets the same drop through
    resp = await client.post(url, headers=org.headers, json={"target": "draft", "max_drop": 4})
    created = resp.json()
    await _run_evaluation_job(created["baseline_run_id"], redis)
    await _run_evaluation_job(created["target_run_id"], redis)
    report = (
        await client.get(f"/api/v1/evaluation/checks/{created['check_id']}", headers=org.headers)
    ).json()
    assert report["passed"] is True and report["delta"] == -3.0
    assert report["regressed_items"] == []


@pytest.mark.asyncio
async def test_check_input_is_validated(client: AsyncClient, redis):
    org = await create_org_with_agent(client)
    suite_id = await _suite(client, org, await _saved_conversation(client, org))
    url = f"/api/v1/evaluation/test-suites/{suite_id}/check"
    for body in ({"target": "saved"}, {"target": "nope"}, {"target": "live", "max_drop": -1}):
        assert (await client.post(url, headers=org.headers, json=body)).status_code == 422
    # no judge given and the suite was never run
    assert (await client.post(url, headers=org.headers, json={"target": "live"})).status_code == 400
    unknown = await client.get(f"/api/v1/evaluation/checks/{uuid.uuid4()}", headers=org.headers)
    assert unknown.status_code == 404


async def _queued_suite_runs() -> list[dict]:
    from sqlalchemy import select

    from apex.core.database import AsyncSessionLocal
    from apex.models.job import Job

    async with AsyncSessionLocal() as session:
        jobs = (await session.execute(select(Job).where(Job.type == "suite_run"))).scalars().all()
        return [dict(j.payload) for j in jobs]


@pytest.mark.asyncio
async def test_saving_a_draft_queues_one_check_for_run_on_change_suites(
    client: AsyncClient, redis
):
    org = await create_org_with_agent(client)
    judge_id = await _judge_config(client, org)
    saved_id = await _saved_conversation(client, org)
    watched = await _suite(client, org, saved_id, run_on_change=True)
    plain = await _suite(client, org, saved_id)
    await _run_evaluation_job(await _suite_run(client, org, watched, judge_id, "live"), redis)

    await _draft_with_answer(client, org, "First.")
    await _draft_with_answer(client, org, "Second.")

    queued = [p for p in await _queued_suite_runs() if p["suite_id"] in (watched, plain)]
    assert [(p["suite_id"], p["target"], p["check"]) for p in queued] == [(watched, "draft", True)]

    from apex.core.config import settings
    from apex.core.database import AsyncSessionLocal
    from apex.jobs.context import JobContext
    from apex.jobs.handlers import build_default_handlers
    from apex.runtime.factory import build_runtime

    async def _extend_lease() -> None:
        return None

    ctx = JobContext(AsyncSessionLocal, settings, 1, build_runtime, _extend_lease)
    await build_default_handlers(redis)["suite_run"](queued[0], ctx)
    runs = (await client.get(
        f"/api/v1/evaluation/test-suites/{watched}/runs", headers=org.headers
    )).json()
    assert sorted(r["target"] for r in runs) == ["draft", "live", "live"]
