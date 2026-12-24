"""Test doubles (mock LLM provider, fake embeddings) work in tests and cannot be enabled elsewhere."""

import pytest

from apex.ml.rag.embeddings import create_embedding_service
from apex.ml.rag.fake_embeddings import FAKE_EMBEDDING_DIM, fake_embedding
from apex.services.model_factory import create_conduit_model


@pytest.mark.parametrize("env", ["development", "production", "staging", ""])
def test_mock_provider_rejected_outside_test(env):
    with pytest.raises(ValueError, match="Unsupported provider"):
        create_conduit_model("mock", "m", None, environment=env)


@pytest.mark.parametrize("env", ["development", "production", "staging", ""])
def test_fake_embeddings_rejected_outside_test(env):
    with pytest.raises(ValueError, match="only available"):
        create_embedding_service("fake", "x", 8, env)


@pytest.mark.asyncio
async def test_scripted_model_replays_text_then_tool_call():
    config = {
        "replies": [
            {"tool_call": {"name": "search", "arguments": {"q": "hi"}}},
            "done",
        ]
    }
    model = create_conduit_model("mock", "m", None, config=config, environment="test")
    first = await model.chat([])
    assert first.tool_calls and first.tool_calls[0].function.name == "search"
    assert first.tool_calls[0].function.arguments == {"q": "hi"}
    second = await model.chat([])
    assert second.extract_content() == "done" and not second.tool_calls


@pytest.mark.asyncio
async def test_fake_embeddings_are_deterministic_384_dim():
    service = create_embedding_service("fake", "x", 8, "test")
    out = await service.embed(["hello world", "hello world"])
    a, b = out["embeddings"]
    assert a == b and len(a) == FAKE_EMBEDDING_DIM
    assert fake_embedding("paris france") != fake_embedding("plants sunlight")
