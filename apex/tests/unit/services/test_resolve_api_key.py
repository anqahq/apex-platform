import pytest

from apex.runtime.providers import resolve_api_key


def test_default_env_var_per_provider(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    assert resolve_api_key("groq") == "k"


def test_explicit_env_var_wins(monkeypatch):
    monkeypatch.setenv("MY_KEY", "mine")
    assert resolve_api_key("openai", api_key_env_var="MY_KEY") == "mine"


def test_keyless_and_auth_none(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert resolve_api_key("ollama") is None
    assert resolve_api_key("openai", auth_type="none") is None
    assert resolve_api_key("openai", connection_type="openai_compatible") is None


def test_missing_key_raises(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        resolve_api_key("anthropic", label="c")


def test_mock_rejected_outside_test(monkeypatch):
    from apex.core.config import settings

    monkeypatch.setattr(settings, "environment", "production")
    with pytest.raises(ValueError):
        resolve_api_key("mock")


def test_openrouter_default_env_var(monkeypatch):
    key = "-".join(["fake", "or", "key"])
    monkeypatch.setenv("OPENROUTER_API_KEY", key)
    assert resolve_api_key("openrouter") == key
    monkeypatch.delenv("OPENROUTER_API_KEY")
    with pytest.raises(ValueError, match="OPENROUTER_API_KEY"):
        resolve_api_key("openrouter")
