import pytest
from langchain_anthropic import ChatAnthropic
from langchain_groq import ChatGroq
from langchain_openai import AzureChatOpenAI, ChatOpenAI

from apex.core.config import Settings
from apex.runtime import ModelSpec
from apex.runtime.factory import build_runtime
from apex.runtime.langchain_models import ScriptedChatModel, build_chat_model
from apex.runtime.langgraph_adapter import LangGraphRuntime


def spec(provider: str, **kw) -> ModelSpec:
    return ModelSpec(provider=provider, model_id="m", environment="test", **kw)


def test_openai() -> None:
    m = build_chat_model(spec("openai", api_key="k"))
    assert isinstance(m, ChatOpenAI) and not isinstance(m, AzureChatOpenAI)
    assert m.model_name == "m"


def test_openai_requires_key() -> None:
    with pytest.raises(ValueError, match="API key"):
        build_chat_model(spec("openai"))


def test_anthropic_and_groq() -> None:
    assert isinstance(build_chat_model(spec("anthropic", api_key="k")), ChatAnthropic)
    assert isinstance(build_chat_model(spec("groq", api_key="k")), ChatGroq)
    for p in ("anthropic", "groq"):
        with pytest.raises(ValueError, match="API key"):
            build_chat_model(spec(p))


def test_ollama_keyless_default_url() -> None:
    m = build_chat_model(spec("ollama"))
    assert isinstance(m, ChatOpenAI)
    assert m.openai_api_base == "http://localhost:11434/v1"


def test_openai_compatible_needs_base_url() -> None:
    with pytest.raises(ValueError, match="base_url"):
        build_chat_model(spec("openai_compatible"))
    m = build_chat_model(spec("openai_compatible", base_url="http://x/v1"))
    assert m.openai_api_base == "http://x/v1"


def test_azure_default_api_version() -> None:
    m = build_chat_model(spec("azure_openai", api_key="k", base_url="https://a.openai.azure.com"))
    assert isinstance(m, AzureChatOpenAI)
    assert m.openai_api_version == "2024-02-01"
    with pytest.raises(ValueError, match="Azure endpoint"):
        build_chat_model(spec("azure_openai", api_key="k"))


def test_unsupported_and_mock_outside_test() -> None:
    with pytest.raises(ValueError, match="Unsupported"):
        build_chat_model(spec("nope"))
    with pytest.raises(ValueError, match="Unsupported"):
        build_chat_model(ModelSpec(provider="mock", model_id="m", environment="production"))


async def test_scripted_replays_cycles_and_reports_usage() -> None:
    m = build_chat_model(
        spec(
            "mock",
            config={
                "replies": [
                    "one",
                    {"tool_call": {"name": "t", "arguments": {"a": 1}}, "text": "x"},
                ]
            },
        )
    )
    assert isinstance(m, ScriptedChatModel)
    r1 = await m.ainvoke("hi")
    r2 = await m.ainvoke("hi")
    r3 = await m.ainvoke("hi")
    assert r1.content == "one" and r3.content == "one"
    assert r2.content == "x"
    assert r2.tool_calls[0]["name"] == "t" and r2.tool_calls[0]["args"] == {"a": 1}
    assert r2.tool_calls[0]["id"] == "call_1"
    assert (r1.usage_metadata["input_tokens"], r1.usage_metadata["output_tokens"],
            r1.usage_metadata["total_tokens"]) == (10, 5, 15)


def test_default_reply() -> None:
    assert build_chat_model(spec("mock")).replies == ["Mock response"]


def test_selector() -> None:
    assert Settings().agent_runtime == "langgraph"
    assert isinstance(build_runtime(), LangGraphRuntime)
    assert isinstance(build_runtime("langgraph"), LangGraphRuntime)
    assert build_runtime("langgraph") is not build_runtime("langgraph")
    with pytest.raises(ValueError, match="AGENT_RUNTIME"):
        build_runtime("legacy")


def test_selector_reads_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    from apex.core.config import settings

    monkeypatch.setattr(settings, "agent_runtime", "langgraph")
    assert isinstance(build_runtime(), LangGraphRuntime)


def test_setting_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_RUNTIME", "langgraph")
    assert Settings().agent_runtime == "langgraph"


@pytest.mark.parametrize("provider", ["openai", "anthropic", "groq", "azure_openai", "ollama"])
def test_provider_models_carry_request_timeout(
    provider: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from apex.core.config import settings

    monkeypatch.setattr(settings, "provider_request_timeout_seconds", 42.0)
    m = build_chat_model(spec(provider, api_key="k", base_url="https://x.example/v1"))
    timeout = getattr(m, "request_timeout", None) or getattr(m, "default_request_timeout", None)
    assert timeout == 42.0
    assert m.max_retries == 0


def test_timeout_setting_default() -> None:
    assert Settings().provider_request_timeout_seconds == 60.0


def test_openrouter_default_base_url_and_key() -> None:
    key = "-".join(["fake", "or", "key"])
    m = build_chat_model(spec("openrouter", api_key=key))
    assert isinstance(m, ChatOpenAI) and not isinstance(m, AzureChatOpenAI)
    assert m.openai_api_base == "https://openrouter.ai/api/v1"
    assert m.openai_api_key is not None and m.openai_api_key.get_secret_value() == key


def test_openrouter_requires_key() -> None:
    with pytest.raises(ValueError, match="API key"):
        build_chat_model(spec("openrouter"))
