"""First-registration model bootstrap: first org only, key handling, failures never block."""

import logging
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr

from apex.core import secret_box
from apex.core.config import settings
from apex.runtime.providers import is_denied_env_var
from apex.services.auth_service import AuthService
from apex.services.connection_service import ConnectionService
from apex.services.model_bootstrap import (
    JUDGE_NAME,
    BootstrapConfig,
    ModelBootstrap,
    build_model_bootstrap,
)

KEY = "sk-" + "b" * 24


def _session():
    @asynccontextmanager
    async def nested():
        yield

    return MagicMock(begin_nested=nested, commit=AsyncMock())


def _bootstrap(config: BootstrapConfig, *, enc_key: str | None = None):
    created: dict = {}

    async def conn_create(**kw):
        created["connection"] = kw
        return SimpleNamespace(id=uuid4(), **kw)


    conn_repo = MagicMock(create=AsyncMock(side_effect=conn_create))
    async def ref_create(**kw):
        created["model_ref"] = kw
        created["model_ref_result"] = SimpleNamespace(id=uuid4(), **kw)
        return created["model_ref_result"]

    model_refs = MagicMock(create=AsyncMock(side_effect=ref_create))
    judges = MagicMock(create=AsyncMock(side_effect=lambda **kw: created.setdefault("judge", kw)))
    connections = ConnectionService(
        conn_repo,
        encryption_key=lambda: enc_key if enc_key is not None else Fernet.generate_key().decode(),
        allow_private_urls=lambda: True,
    )
    return ModelBootstrap(_session(), connections, model_refs, judges, config), created


@pytest.mark.asyncio
async def test_bootstrap_creates_connection_model_ref_and_judge_with_encrypted_key():
    enc = Fernet.generate_key().decode()
    boot, created = _bootstrap(BootstrapConfig("openai", "gpt-4o-mini", api_key=KEY), enc_key=enc)
    org, user = uuid4(), uuid4()

    await boot.run(org, user)

    conn = created["connection"]
    assert conn["auth_type"] == "stored" and conn["api_key_last4"] == KEY[-4:]
    assert KEY not in conn["api_key_encrypted"]
    assert secret_box.decrypt(conn["api_key_encrypted"], enc) == KEY
    assert conn["key_updated_by"] == user and conn["organization_id"] == org
    assert created["model_ref"]["runtime_id"] == "gpt-4o-mini"
    assert created["judge"]["name"] == JUDGE_NAME
    assert created["judge"]["model_ref_id"] is not None
    assert created["judge"]["rubric"] == {"groundedness": "1-5", "helpfulness": "1-5"}


@pytest.mark.asyncio
async def test_bootstrap_keyless_local_model():
    boot, created = _bootstrap(BootstrapConfig("ollama", "qwen2.5:3b", base_url="http://ollama:11434/v1"))
    await boot.run(uuid4(), uuid4())
    conn = created["connection"]
    assert conn["connection_type"] == "ollama" and conn["auth_type"] == "none"
    assert conn["base_url"] == "http://ollama:11434/v1" and "api_key_encrypted" not in conn
    assert created["model_ref"]["runtime_id"] == "qwen2.5:3b"
    assert created["judge"]["model_ref_id"] == created["model_ref_result"].id


@pytest.mark.asyncio
async def test_bad_encryption_key_is_swallowed_and_key_never_logged(caplog):
    boot, created = _bootstrap(BootstrapConfig("openai", "gpt-4o-mini", api_key=KEY), enc_key="not-a-key")
    with caplog.at_level(logging.DEBUG):
        await boot.run(uuid4(), uuid4())
    assert "model_ref" not in created
    assert "Model bootstrap skipped: Set APEX_ENCRYPTION_KEY" in caplog.text
    assert KEY not in caplog.text


@pytest.mark.asyncio
async def test_missing_encryption_key_is_named_in_log(caplog):
    boot, created = _bootstrap(BootstrapConfig("openai", "gpt-4o-mini", api_key=KEY), enc_key="")
    with caplog.at_level(logging.DEBUG):
        await boot.run(uuid4(), uuid4())
    assert "model_ref" not in created
    assert "APEX_ENCRYPTION_KEY" in caplog.text
    assert KEY not in caplog.text


@pytest.mark.asyncio
async def test_missing_model_is_swallowed():
    boot, created = _bootstrap(BootstrapConfig("openai", "", api_key=KEY))
    await boot.run(uuid4(), uuid4())
    assert created == {}


def test_build_is_none_without_provider(monkeypatch):
    monkeypatch.setattr(settings, "apex_bootstrap_provider", "")
    assert build_model_bootstrap(MagicMock()) is None


def test_build_reads_settings_and_repr_hides_key(monkeypatch):
    monkeypatch.setattr(settings, "apex_bootstrap_provider", "OpenAI")
    monkeypatch.setattr(settings, "apex_bootstrap_model", "gpt-4o-mini")
    monkeypatch.setattr(settings, "apex_bootstrap_api_key", SecretStr(KEY))
    boot = build_model_bootstrap(MagicMock())
    assert boot is not None and boot.config.provider == "openai" and boot.config.api_key == KEY
    assert KEY not in repr(boot.config) and KEY not in repr(settings.apex_bootstrap_api_key)


def test_bootstrap_vars_cannot_be_shared_env_keys():
    allow = frozenset({"APEX_BOOTSTRAP_API_KEY"})
    assert is_denied_env_var("APEX_BOOTSTRAP_API_KEY", allow)


def _auth(*, org_exists: bool, bootstrap):
    org = SimpleNamespace(id=uuid4(), name="Acme", slug="acme")
    member = SimpleNamespace(role="org_admin", organization_id=org.id)
    users = MagicMock(
        any_exists=AsyncMock(return_value=False),
        lock_signup=AsyncMock(),
        get_by_email=AsyncMock(return_value=None),
        find_by_email_ci=AsyncMock(return_value=[]),
        add=AsyncMock(side_effect=lambda u: setattr(u, "id", uuid4()) or u),
    )
    memberships = MagicMock(
        any_organization_exists=AsyncMock(return_value=org_exists),
        add_organization=AsyncMock(return_value=org),
        add=AsyncMock(return_value=member),
    )
    return AuthService(
        session=MagicMock(commit=AsyncMock()),
        users=users,
        memberships=memberships,
        sso_configs=MagicMock(),
        role_repo=MagicMock(seed_builtins=AsyncMock(), get_by_name=AsyncMock(return_value=None)),
        role_service=MagicMock(resolve_permissions=AsyncMock(return_value=[])),
        refresh_tokens=MagicMock(issue=AsyncMock(return_value="r")),
        throttle=MagicMock(),
        allow_signup=True,
        model_bootstrap=bootstrap,
    ), org


@pytest.mark.asyncio
async def test_register_bootstraps_first_org_only():
    first = MagicMock(run=AsyncMock())
    svc, org = _auth(org_exists=False, bootstrap=first)
    session = await svc.register("a@example.com", "A", "pw-123456", None)
    first.run.assert_awaited_once_with(org.id, session.user.id)

    second = MagicMock(run=AsyncMock())
    svc, _ = _auth(org_exists=True, bootstrap=second)
    await svc.register("b@example.com", "B", "pw-123456", None)
    second.run.assert_not_awaited()


@pytest.mark.asyncio
async def test_register_without_bootstrap_config_is_unchanged():
    svc, _ = _auth(org_exists=False, bootstrap=None)
    assert (await svc.register("a@example.com", "A", "pw-123456", None)).access_token
    svc.users.lock_signup.assert_not_awaited()


@pytest.mark.asyncio
async def test_register_succeeds_when_bootstrap_fails():
    boot, _ = _bootstrap(BootstrapConfig("openai", "m", api_key=KEY), enc_key="bad")
    svc, _ = _auth(org_exists=False, bootstrap=boot)
    assert (await svc.register("a@example.com", "A", "pw-123456", None)).access_token
