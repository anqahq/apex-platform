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
    """In-memory Redis on the app (conversation state + run enqueue); no server needed."""
    from apex.api.main import app
    from apex.core.config import settings
    from apex.storage.conversation_state_store import ConversationStateStore

    client = fakeredis.FakeRedis(decode_responses=True)
    store = ConversationStateStore(client, ttl_seconds=settings.conversation_state_ttl_seconds)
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
