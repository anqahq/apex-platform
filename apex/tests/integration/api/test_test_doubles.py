"""Chat and knowledge ingestion/search work with the test doubles: no network, no API keys."""

import os

import pytest
from httpx import AsyncClient

from tests.integration.api.conftest import KbWithDocs, OrgWithAgent, create_org_with_agent

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)


@pytest.mark.asyncio
async def test_chat_returns_scripted_reply(client: AsyncClient, org_with_agent: OrgWithAgent):
    resp = await client.post(
        f"/api/v1/agents/{org_with_agent.agent_id}/chat",
        headers=org_with_agent.headers,
        json={"message": "hi"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["content"] == "Hello from the mock model."


@pytest.mark.asyncio
async def test_each_chat_request_starts_script_from_first_reply(client: AsyncClient):
    org = await create_org_with_agent(client, replies=["one", "two"])
    contents = []
    for _ in range(2):
        resp = await client.post(
            f"/api/v1/agents/{org.agent_id}/chat", headers=org.headers, json={"message": "hi"}
        )
        assert resp.status_code == 200, resp.text
        contents.append(resp.json()["content"])
    # the model is built per request, so the script restarts: deterministic regardless of history
    assert contents == ["one", "one"]


@pytest.mark.asyncio
async def test_search_finds_ingested_document(client: AsyncClient, kb_with_docs: KbWithDocs):
    resp = await client.post(
        f"/api/v1/knowledge/knowledge-bases/{kb_with_docs.kb_id}/search",
        headers=kb_with_docs.org.headers,
        json={"query": "capital of France", "k": 1},
    )
    assert resp.status_code == 200, resp.text
    assert "Paris" in str(resp.json())


@pytest.mark.asyncio
async def test_chat_with_kb_tool_works_under_fakes(client: AsyncClient, kb_with_docs: KbWithDocs):
    org = kb_with_docs.org
    upd = await client.put(
        f"/api/v1/agents/{org.agent_id}",
        headers=org.headers,
        json={"knowledge_base_ids": [kb_with_docs.kb_id]},
    )
    assert upd.status_code == 200, upd.text
    resp = await client.post(
        f"/api/v1/agents/{org.agent_id}/chat", headers=org.headers, json={"message": "capital?"}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["content"] == "Hello from the mock model."


@pytest.mark.asyncio
async def test_chat_request_is_traced_with_server_and_db_spans(
    client: AsyncClient, org_with_agent: OrgWithAgent
):
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from opentelemetry.trace import SpanKind
    from types import SimpleNamespace

    from apex.api.main import app
    from apex.core.database import engine
    from apex.core.telemetry import setup_telemetry, shutdown_telemetry

    exporter = InMemorySpanExporter()
    config = SimpleNamespace(
        otel_exporter_otlp_endpoint="http://collector.invalid:4318",
        otel_service_name="apex-test",
        otel_sample_ratio=1.0,
        langfuse_host=None,
        langfuse_public_key=None,
        langfuse_secret_key=None,
    )
    # earlier tests already built the app's middleware stack; rebuild it so the tracing
    # middleware added by instrument_app is part of it
    app.middleware_stack = None
    setup_telemetry(app, engine, config, exporter)
    try:
        resp = await client.post(
            f"/api/v1/agents/{org_with_agent.agent_id}/chat",
            headers=org_with_agent.headers,
            json={"message": "hi"},
        )
    finally:
        await shutdown_telemetry(app, engine)
        app.middleware_stack = None
    assert resp.status_code == 200, resp.text

    spans = exporter.get_finished_spans()
    server = [s for s in spans if s.kind == SpanKind.SERVER and "/chat" in s.name]
    assert server, [s.name for s in spans]
    trace_id = server[0].context.trace_id
    db = [s for s in spans if s.attributes.get("db.system") == "postgresql"]
    assert any(s.context.trace_id == trace_id for s in db)
