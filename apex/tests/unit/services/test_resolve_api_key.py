import pytest

from apex.runtime.providers import ENV_VAR_UNAVAILABLE, resolve_api_key

ALL = frozenset({"OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "MY_KEY"})


def test_default_env_var_per_provider(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    assert resolve_api_key("groq", allowlist=ALL) == "k"


def test_explicit_env_var_wins(monkeypatch):
    monkeypatch.setenv("MY_KEY", "mine")
    assert resolve_api_key("openai", api_key_env_var="MY_KEY", allowlist=ALL) == "mine"


def test_keyless_and_auth_none(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert resolve_api_key("ollama", allowlist=ALL) is None
    assert resolve_api_key("openai", auth_type="none", allowlist=ALL) is None
    assert resolve_api_key("openai", connection_type="openai_compatible", allowlist=ALL) is None


def test_unset_variable_gives_uniform_error(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ValueError) as e:
        resolve_api_key("anthropic", label="c", allowlist=ALL)
    assert str(e.value) == ENV_VAR_UNAVAILABLE


def test_mock_rejected_outside_test(monkeypatch):
    from apex.core.config import settings

    monkeypatch.setattr(settings, "environment", "production")
    with pytest.raises(ValueError):
        resolve_api_key("mock")


def test_openrouter_default_env_var(monkeypatch):
    key = "-".join(["fake", "or", "key"])
    monkeypatch.setenv("OPENROUTER_API_KEY", key)
    assert resolve_api_key("openrouter", allowlist=ALL) == key
    monkeypatch.delenv("OPENROUTER_API_KEY")
    with pytest.raises(ValueError, match=ENV_VAR_UNAVAILABLE):
        resolve_api_key("openrouter", allowlist=ALL)


def test_empty_allowlist_is_default_and_refuses_everything(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    with pytest.raises(ValueError, match=ENV_VAR_UNAVAILABLE):
        resolve_api_key("openai")


@pytest.mark.parametrize(
    "name",
    ["SECRET_KEY", "APEX_ENCRYPTION_KEY", "DATABASE_URL", "REDIS_URL", "POSTGRES_PASSWORD",
     "POSTGRES_USER", "LANGFUSE_SECRET_KEY", "LANGFUSE_HOST", "DB_PASSWORD", "MY_SECRET_TOKEN"],
)
def test_denied_names_refused_even_if_allowlisted(monkeypatch, name):
    monkeypatch.setenv(name, "value")
    with pytest.raises(ValueError) as e:
        resolve_api_key("openai", api_key_env_var=name, allowlist=frozenset({name}))
    assert str(e.value) == ENV_VAR_UNAVAILABLE


def test_not_allowlisted_name_is_refused_with_same_message(monkeypatch):
    monkeypatch.setenv("OTHER_VAR", "x")
    with pytest.raises(ValueError) as e:
        resolve_api_key("openai", api_key_env_var="OTHER_VAR", allowlist=ALL)
    assert str(e.value) == ENV_VAR_UNAVAILABLE


def test_secret_fragment_allowed_only_for_explicit_api_key_names(monkeypatch):
    monkeypatch.setenv("VENDOR_SECRET_API_KEY", "v")
    assert (
        resolve_api_key(
            "openai", api_key_env_var="VENDOR_SECRET_API_KEY",
            allowlist=frozenset({"VENDOR_SECRET_API_KEY"}),
        )
        == "v"
    )


@pytest.mark.parametrize("url", ["https://attacker.example/v1", "http://127.0.0.1:9/v1"])
def test_env_key_refused_for_custom_base_url(monkeypatch, url):
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    with pytest.raises(ValueError, match="default URL"):
        resolve_api_key("openai", base_url=url, allowlist=ALL)
    with pytest.raises(ValueError, match="default URL"):
        resolve_api_key("openai", api_key_env_var="MY_KEY", base_url=url, allowlist=ALL)


def test_env_key_allowed_for_default_url(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    assert resolve_api_key("openai", base_url="https://api.openai.com/v1/", allowlist=ALL) == "k"


def test_azure_env_key_needs_operator_endpoint(monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "k")
    allow = frozenset({"AZURE_OPENAI_API_KEY"})
    monkeypatch.delenv("AZURE_OPENAI_ENDPOINT", raising=False)
    with pytest.raises(ValueError, match="default URL"):
        resolve_api_key("azure_openai", base_url="https://r.openai.azure.com", allowlist=allow)
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://r.openai.azure.com")
    assert resolve_api_key("azure_openai", base_url="https://r.openai.azure.com/", allowlist=allow) == "k"
    with pytest.raises(ValueError, match="default URL"):
        resolve_api_key("azure_openai", base_url="https://evil.example", allowlist=allow)


def test_keyless_provider_with_env_var_and_custom_url_refused(monkeypatch):
    monkeypatch.setenv("MY_KEY", "k")
    with pytest.raises(ValueError, match="default URL"):
        resolve_api_key("ollama", api_key_env_var="MY_KEY", base_url="http://x.example", allowlist=ALL)
