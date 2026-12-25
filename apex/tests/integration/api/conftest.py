"""Shared fixtures for API integration tests."""

import hmac
import hashlib
import asyncio
import os
import uuid
from dataclasses import dataclass

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

# Skip all integration tests if no test DB is configured
pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)


@pytest.fixture(autouse=True)
def _test_doubles(monkeypatch):
    """Run the API with the scripted mock LLM provider and fake embeddings (no network, no keys)."""
    from apex.api import providers
    from apex.core.config import settings
    from apex.jobs import handlers
    from apex.storage.vector_store import create_vector_store

    monkeypatch.setattr(settings, "environment", "test")
    monkeypatch.setattr(settings, "embedding_provider", "fake")
    monkeypatch.setattr(providers, "_embedding_service", None)
    # With the in-memory store every create_vector_store() call is a separate instance, so the
    # embed handler and the search route would not see each other's vectors; share one.
    shared_store = create_vector_store()
    monkeypatch.setattr(providers, "_vector_store", shared_store)
    monkeypatch.setattr(handlers, "create_vector_store", lambda: shared_store)
    yield
    providers._embedding_service = None


async def run_embed_jobs() -> int:
    """Claim and run every queued ``embed_documents`` job through the registered handler
    (what the worker does); returns how many ran."""
    from apex.core.config import settings
    from apex.core.database import AsyncSessionLocal
    from apex.jobs.context import JobContext
    from apex.jobs.enqueue import EMBED_DOCUMENTS
    from apex.jobs.handlers import build_default_handlers
    from apex.repositories.job_repository import JobRepository

    async def _extend_lease() -> bool:
        return True

    def _no_runtime():
        raise AssertionError("embed_documents must not need an agent runtime")

    handler = build_default_handlers(None)[EMBED_DOCUMENTS]  # type: ignore[arg-type]
    ran = 0
    while True:
        async with AsyncSessionLocal() as session:
            repo = JobRepository(session)
            job = await repo.claim("test-worker", [EMBED_DOCUMENTS], 60)
            await session.commit()
            if job is None:
                return ran
            job_id, payload, attempt = job.id, dict(job.payload), job.attempts
        ctx = JobContext(AsyncSessionLocal, settings, attempt, _no_runtime, _extend_lease)
        await handler(payload, ctx)
        async with AsyncSessionLocal() as session:
            repo = JobRepository(session)
            done = await repo.get(job_id)
            assert done is not None
            await repo.complete(done)
            await session.commit()
        ran += 1


@pytest_asyncio.fixture(autouse=True)
async def _dispose_engine():
    """Tests that use AsyncSessionLocal directly (no ``client``) also run on their own
    event loop; drop pooled asyncpg connections after each so none cross loops."""
    yield
    if os.getenv("DATABASE_URL"):
        from apex.core.database import engine

        await engine.dispose()


def _signed_license_key() -> str:
    from apex.core.config import _LICENSE_HMAC_KEY

    payload = "integration-tests"
    return f"{payload}." + hmac.new(_LICENSE_HMAC_KEY, payload.encode(), hashlib.sha256).hexdigest()


@pytest.fixture
def enterprise(monkeypatch):
    """Turn enterprise mode on by setting the underlying license key (is_enterprise is a
    read-only property derived from it)."""
    from apex.core.config import settings

    monkeypatch.setattr(settings, "apex_license_key", _signed_license_key())


@pytest.fixture
def community(monkeypatch):
    from apex.core.config import settings

    monkeypatch.setattr(settings, "apex_license_key", "")


@pytest_asyncio.fixture
async def client():
    # Function scope: each test runs on its own event loop, and the app's global
    # engine pools asyncpg connections bound to the loop that created them.
    # Dispose the pool after every test so no connection crosses loops.
    from apex.api.main import app
    from apex.core.database import engine

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac
    await engine.dispose()


async def register_and_login(client: AsyncClient, email: str, password: str, org_name: str) -> str:
    """Register a new user+org and return a JWT token."""
    resp = await client.post("/api/v1/auth/register", json={
        "email": email,
        "password": password,
        "organization_name": org_name,
    })
    assert resp.status_code in (200, 201), f"register failed: {resp.text}"
    data = resp.json()
    return data["access_token"]


async def create_model_ref(client: AsyncClient, token: str) -> str:
    """Create a connection + model ref for the caller's org and return the model_ref id."""
    headers = {"Authorization": f"Bearer {token}"}
    conn = await client.post("/api/v1/connections", headers=headers, json={
        "name": "test-conn",
        "connection_type": "vendor_api",
        "provider": "mock",
        "auth_type": "none",
    })
    assert conn.status_code == 201, conn.text
    ref = await client.post("/api/v1/model-refs", headers=headers, json={
        "name": "test-model",
        "runtime_id": "mock",
        "connection_id": conn.json()["id"],
    })
    assert ref.status_code == 201, ref.text
    return ref.json()["id"]


@dataclass(frozen=True)
class OrgWithAgent:
    token: str
    headers: dict[str, str]
    connection_id: str
    model_ref_id: str
    agent_id: str


async def create_org_with_agent(
    client: AsyncClient,
    *,
    replies: list | None = None,
    tool_ids: list[str] | None = None,
) -> OrgWithAgent:
    """Register an org and create connection (mock provider), model ref (scripted replies) and agent."""
    suffix = uuid.uuid4().hex[:8]
    token = await register_and_login(client, f"e2-{suffix}@test.example", "Test1234!", f"E2-{suffix}")
    headers = {"Authorization": f"Bearer {token}"}
    conn = await client.post("/api/v1/connections", headers=headers, json={
        "name": f"mock-conn-{suffix}",
        "connection_type": "vendor_api",
        "provider": "mock",
        "auth_type": "none",
    })
    assert conn.status_code == 201, conn.text
    ref = await client.post("/api/v1/model-refs", headers=headers, json={
        "name": f"mock-model-{suffix}",
        "runtime_id": "mock",
        "connection_id": conn.json()["id"],
        "config": {"replies": replies or ["Hello from the mock model."]},
    })
    assert ref.status_code == 201, ref.text
    agent_body = {
        "name": f"agent-{suffix}",
        "model_ref_id": ref.json()["id"],
        "system_message": "You are a test agent.",
    }
    if tool_ids:
        agent_body["tool_ids"] = tool_ids
    agent = await client.post("/api/v1/agents", headers=headers, json=agent_body)
    assert agent.status_code == 201, agent.text
    return OrgWithAgent(token, headers, conn.json()["id"], ref.json()["id"], agent.json()["id"])


@pytest_asyncio.fixture
async def org_with_agent(client: AsyncClient) -> OrgWithAgent:
    return await create_org_with_agent(client)


DEFAULT_DOCS = [
    {"content": "The capital of France is Paris.", "source": "france.txt"},
    {"content": "Photosynthesis converts sunlight into chemical energy in plants.", "source": "plants.txt"},
]


@dataclass(frozen=True)
class KbWithDocs:
    org: OrgWithAgent
    kb_id: str


@pytest_asyncio.fixture
async def kb_with_docs(client: AsyncClient, org_with_agent: OrgWithAgent) -> KbWithDocs:
    """A knowledge base in the org with two small documents ingested using fake embeddings."""
    headers = org_with_agent.headers
    kb = await client.post("/api/v1/knowledge/knowledge-bases", headers=headers, json={"name": "e2-kb"})
    assert kb.status_code == 201, kb.text
    kb_id = kb.json()["id"]
    up = await client.post(
        f"/api/v1/knowledge/knowledge-bases/{kb_id}/documents",
        headers=headers,
        json={"documents": DEFAULT_DOCS},
    )
    assert up.status_code == 201, up.text
    await run_embed_jobs()
    for _ in range(50):
        docs = await client.get(
            f"/api/v1/knowledge/knowledge-bases/{kb_id}/documents", headers=headers
        )
        assert docs.status_code == 200, docs.text
        statuses = {d["status"] for d in docs.json()}
        assert "failed" not in statuses, docs.text
        if statuses == {"ready"}:
            break
        await asyncio.sleep(0.2)
    else:
        raise AssertionError(f"documents not ready: {statuses}")
    return KbWithDocs(org_with_agent, kb_id)
