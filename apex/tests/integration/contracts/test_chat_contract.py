"""Contract: chat journey — create agent, chat, multi-turn history, KB tool call, usage, auth."""

import os
import uuid

import pytest
from httpx import AsyncClient

from apex.api.main import app
from apex.storage.conversation_state_store import MemoryConversationStateStore
from tests.integration.api.conftest import (
    KbWithDocs,
    OrgWithAgent,
    create_org_with_agent,
)

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)

REJECTED_UNAUTHENTICATED = {401, 403}
REJECTED_CROSS_ORG = {400, 403, 404}


def _chat_url(agent_id: str) -> str:
    return f"/api/v1/agents/{agent_id}/chat"


async def _chat(client: AsyncClient, org: OrgWithAgent, **body) -> dict:
    resp = await client.post(_chat_url(org.agent_id), headers=org.headers, json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.fixture
def conversation_store(monkeypatch) -> MemoryConversationStateStore:
    """The ASGI test client does not run the app lifespan, so inject a state store."""
    store = MemoryConversationStateStore()
    monkeypatch.setattr(app.state, "conversation_state_store", store, raising=False)
    return store


@pytest.mark.asyncio
async def test_chat_response_shape(client: AsyncClient, org_with_agent: OrgWithAgent):
    body = await _chat(client, org_with_agent, message="hello")

    assert body["role"] == "assistant"
    assert body["content"] == "Hello from the mock model."
    assert uuid.UUID(body["id"])
    assert body["timestamp"].endswith("Z")
    assert isinstance(body["iterations"], int) and body["iterations"] >= 1
    assert body["low_confidence"] is False
    assert not body["tool_calls"]


@pytest.mark.asyncio
async def test_chat_returns_the_supplied_conversation_id_or_a_new_one(
    client: AsyncClient, conversation_store: MemoryConversationStateStore
):
    org = await create_org_with_agent(client)
    supplied = str(uuid.uuid4())

    assert (await _chat(client, org, message="hi", conversation_id=supplied))["conversation_id"] == supplied

    fresh = (await _chat(client, org, message="hi"))["conversation_id"]
    assert uuid.UUID(fresh) and fresh != supplied
    state = await client.get(
        f"/api/v1/agents/{org.agent_id}/conversations/{fresh}/state", headers=org.headers
    )
    assert state.status_code == 200, state.text


@pytest.mark.asyncio
async def test_chat_usage_fields_present(client: AsyncClient, org_with_agent: OrgWithAgent):
    usage = (await _chat(client, org_with_agent, message="hello"))["usage"]

    assert usage is not None
    assert {"input_tokens", "output_tokens", "total_tokens"} <= usage.keys()
    assert usage["input_tokens"] > 0
    assert usage["output_tokens"] > 0
    assert usage["total_tokens"] >= usage["input_tokens"]


@pytest.mark.asyncio
async def test_multi_turn_conversation_keeps_history(
    client: AsyncClient, conversation_store: MemoryConversationStateStore
):
    org = await create_org_with_agent(client, replies=["noted"])
    conversation_id = str(uuid.uuid4())
    state_url = f"/api/v1/agents/{org.agent_id}/conversations/{conversation_id}/state"

    await _chat(client, org, message="my name is Ada", conversation_id=conversation_id)
    await _chat(client, org, message="what is my name?", conversation_id=conversation_id)

    resp = await client.get(state_url, headers=org.headers)
    assert resp.status_code == 200, resp.text
    state = resp.json()
    turns = [(m["role"], m["content"]) for m in state["messages"] if m["role"] in ("user", "assistant")]
    assert turns == [
        ("user", "my name is Ada"),
        ("assistant", "noted"),
        ("user", "what is my name?"),
        ("assistant", "noted"),
    ]
    assert state["metadata"]["conversation_id"] == conversation_id
    assert state["metadata"]["agent_id"] == org.agent_id
    assert state["metadata"]["message_count"] == len(state["messages"])


@pytest.mark.asyncio
async def test_conversations_are_isolated_by_id(
    client: AsyncClient, conversation_store: MemoryConversationStateStore
):
    org = await create_org_with_agent(client, replies=["noted"])
    first, second = str(uuid.uuid4()), str(uuid.uuid4())
    await _chat(client, org, message="one", conversation_id=first)
    await _chat(client, org, message="two", conversation_id=second)

    resp = await client.get(
        f"/api/v1/agents/{org.agent_id}/conversations/{second}/state", headers=org.headers
    )
    assert resp.status_code == 200, resp.text
    assert [m["content"] for m in resp.json()["messages"] if m["role"] == "user"] == ["two"]


@pytest.mark.asyncio
async def test_agent_with_kb_tool_makes_one_tool_call_and_returns_text(
    client: AsyncClient, kb_with_docs: KbWithDocs
):
    org, kb_id = kb_with_docs.org, kb_with_docs.kb_id
    replies = [
        {"tool_call": {"name": f"kb-rag-{kb_id}", "arguments": {"query": "capital of France"}}},
        "Retrieved: Paris.",  # consumed by the RAG chain's own model call inside the tool
        "The capital of France is Paris.",
    ]
    ref = await client.put(
        f"/api/v1/model-refs/{org.model_ref_id}", headers=org.headers, json={"config": {"replies": replies}}
    )
    assert ref.status_code == 200, ref.text
    upd = await client.put(
        f"/api/v1/agents/{org.agent_id}", headers=org.headers, json={"knowledge_base_ids": [kb_id]}
    )
    assert upd.status_code == 200, upd.text

    body = await _chat(client, org, message="What is the capital of France?")

    assert len(body["tool_calls"]) == 1
    call = body["tool_calls"][0]
    assert call["name"] == f"kb-rag-{kb_id}"
    assert call["arguments"] == {"query": "capital of France"}
    assert call["id"]
    assert body["content"] == "The capital of France is Paris."
    assert body["usage"]["total_tokens"] > 0


@pytest.mark.asyncio
async def test_chat_without_token_is_rejected(client: AsyncClient, org_with_agent: OrgWithAgent):
    resp = await client.post(_chat_url(org_with_agent.agent_id), json={"message": "hi"})
    assert resp.status_code in REJECTED_UNAUTHENTICATED


@pytest.mark.asyncio
async def test_chat_with_invalid_token_is_rejected(client: AsyncClient, org_with_agent: OrgWithAgent):
    resp = await client.post(
        _chat_url(org_with_agent.agent_id),
        headers={"Authorization": "Bearer not-a-real-token"},
        json={"message": "hi"},
    )
    assert resp.status_code in REJECTED_UNAUTHENTICATED


@pytest.mark.asyncio
async def test_chat_with_other_orgs_agent_is_rejected(client: AsyncClient, org_with_agent: OrgWithAgent):
    other = await create_org_with_agent(client)
    resp = await client.post(
        _chat_url(org_with_agent.agent_id), headers=other.headers, json={"message": "hi"}
    )
    assert resp.status_code in REJECTED_CROSS_ORG
    assert "content" not in resp.json()


@pytest.mark.asyncio
async def test_chat_with_unknown_agent_is_rejected(client: AsyncClient, org_with_agent: OrgWithAgent):
    resp = await client.post(
        _chat_url(str(uuid.uuid4())), headers=org_with_agent.headers, json={"message": "hi"}
    )
    assert resp.status_code in REJECTED_CROSS_ORG


@pytest.mark.asyncio
async def test_chat_rejects_empty_message(client: AsyncClient, org_with_agent: OrgWithAgent):
    resp = await client.post(
        _chat_url(org_with_agent.agent_id), headers=org_with_agent.headers, json={"message": ""}
    )
    assert resp.status_code == 422
