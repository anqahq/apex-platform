"""`mock` provider is rejected at configuration time outside the test environment."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from apex.core.config import settings
from apex.core.exceptions import ValidationError
from apex.services.chat_service import ChatService
from apex.services.connection_service import ConnectionService
from apex.services.model_ref_service import ModelRefService


def _create_kwargs(provider="mock", connection_type="mock"):
    return dict(
        organization_id=uuid4(),
        name="c",
        connection_type=connection_type,
        provider=provider,
        auth_type="none",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("provider,ctype", [("mock", "mock"), ("openai", "mock"), ("mock", "openai")])
async def test_create_connection_rejects_mock_outside_test(monkeypatch, provider, ctype):
    monkeypatch.setattr(settings, "environment", "production")
    repo = AsyncMock()
    with pytest.raises(ValidationError):
        await ConnectionService(repo).create_connection(**_create_kwargs(provider, ctype))
    repo.create.assert_not_called()


@pytest.mark.asyncio
async def test_create_connection_allows_mock_in_test(monkeypatch):
    monkeypatch.setattr(settings, "environment", "test")
    repo = AsyncMock()
    repo.create.return_value = SimpleNamespace(id=uuid4(), name="c")
    await ConnectionService(repo).create_connection(**_create_kwargs())
    repo.create.assert_awaited_once()


@pytest.mark.asyncio
async def test_update_connection_rejects_mock_outside_test(monkeypatch):
    monkeypatch.setattr(settings, "environment", "production")
    repo = AsyncMock()
    with pytest.raises(ValidationError):
        await ConnectionService(repo).update_connection(uuid4(), uuid4(), provider="mock")
    repo.update.assert_not_called()


@pytest.mark.asyncio
async def test_model_ref_rejects_mock_connection_outside_test(monkeypatch):
    monkeypatch.setattr(settings, "environment", "production")
    conn_repo = AsyncMock()
    conn_repo.get_for_org.return_value = SimpleNamespace(provider="mock", connection_type="mock")
    repo = AsyncMock()
    with pytest.raises(ValidationError):
        await ModelRefService(repo, conn_repo).create_model_ref(
            organization_id=uuid4(), name="m", runtime_id="x", connection_id=uuid4()
        )
    repo.create.assert_not_called()


@pytest.mark.asyncio
async def test_model_ref_allows_mock_connection_in_test(monkeypatch):
    monkeypatch.setattr(settings, "environment", "test")
    conn_repo = AsyncMock()
    conn_repo.get_for_org.return_value = SimpleNamespace(provider="mock", connection_type="mock")
    repo = AsyncMock()
    repo.create.return_value = SimpleNamespace(id=uuid4(), name="m")
    await ModelRefService(repo, conn_repo).create_model_ref(
        organization_id=uuid4(), name="m", runtime_id="x", connection_id=uuid4()
    )
    repo.create.assert_awaited_once()


def test_chat_model_spec_raises_value_error_for_mock_outside_test(monkeypatch):
    """Chat routes map ValueError to 400 (routes/chat.py), so this is a 4xx, never a 500."""
    monkeypatch.setattr(settings, "environment", "production")
    conn = SimpleNamespace(
        provider="mock", connection_type="mock", api_key_env_var=None, auth_type="api_key",
        name="c", base_url=None, config={},
    )
    svc = ChatService.__new__(ChatService)
    with pytest.raises(ValueError, match="Unsupported provider"):
        svc._model_spec(conn, "x")
