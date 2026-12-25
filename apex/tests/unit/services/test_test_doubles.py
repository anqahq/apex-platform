"""Test doubles (mock LLM provider, fake embeddings) work in tests and cannot be enabled elsewhere."""

import pytest

from apex.core.config import settings

from apex.ml.rag.embeddings import create_embedding_service
from apex.ml.rag.fake_embeddings import FAKE_EMBEDDING_DIM, fake_embedding
from apex.runtime import ModelSpec
from apex.runtime.langchain_models import build_chat_model
from apex.services.model_factory import ensure_provider_allowed, is_keyless_provider


@pytest.mark.parametrize("env", ["development", "production", "staging", ""])
def test_mock_provider_rejected_outside_test(env):
    with pytest.raises(ValueError, match="Unsupported provider"):
        build_chat_model(ModelSpec(provider="mock", model_id="m", environment=env))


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
    model = build_chat_model(
        ModelSpec(provider="mock", model_id="m", config=config, environment="test")
    )
    first = await model.ainvoke("x")
    assert first.tool_calls and first.tool_calls[0]["name"] == "search"
    assert first.tool_calls[0]["args"] == {"q": "hi"}
    second = await model.ainvoke("x")
    assert second.content == "done" and not second.tool_calls


@pytest.mark.asyncio
async def test_fake_embeddings_are_deterministic_384_dim():
    service = create_embedding_service("fake", "x", 8, "test")
    out = await service.embed(["hello world", "hello world"])
    a, b = out["embeddings"]
    assert a == b and len(a) == FAKE_EMBEDDING_DIM
    assert fake_embedding("paris france") != fake_embedding("plants sunlight")


@pytest.mark.parametrize("env", ["", "production"])
def test_guards_ignore_process_test_setting_when_environment_given(monkeypatch, env):
    monkeypatch.setattr(settings, "environment", "test")
    with pytest.raises(ValueError, match="Unsupported provider"):
        build_chat_model(ModelSpec(provider="mock", model_id="m", environment=env))
    with pytest.raises(ValueError, match="only available"):
        create_embedding_service("fake", "x", 8, env)


def test_mock_not_keyless_outside_test(monkeypatch):
    monkeypatch.setattr(settings, "environment", "production")
    with pytest.raises(ValueError, match="Unsupported provider: mock"):
        ensure_provider_allowed("mock")
    assert not is_keyless_provider("mock")
    monkeypatch.setattr(settings, "environment", "test")
    ensure_provider_allowed("mock")
    assert is_keyless_provider("mock")


@pytest.mark.asyncio
async def test_fake_embedding_service_exposes_embedding_model():
    service = create_embedding_service("fake", "x", 8, "test")
    model = service.embedding_model
    assert model == service.embedding_model
    assert await model.embed_query("paris") == fake_embedding("paris")
    assert await model.embed_texts(["a b", "c"]) == [fake_embedding("a b"), fake_embedding("c")]
