"""Regression: callers must pass update() fields as keyword arguments."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException

from apex.api.v1.routes import knowledge as knowledge_routes
from apex.services.knowledge_service import KnowledgeService
from apex.services.tool_service import ToolService


def _strict_update(**_ignored):
    """AsyncMock whose side_effect mimics BaseRepository.update(self, id, **kwargs)."""

    async def update(id, **kwargs):  # noqa: A002
        return SimpleNamespace(id=id, **kwargs)

    return AsyncMock(side_effect=update)


def _assert_kwargs_only(mock: AsyncMock, id_, **expected) -> None:
    mock.assert_awaited_once()
    args, kwargs = mock.await_args
    assert args == (id_,)
    assert kwargs == expected


def _kb_service(kb_repo) -> KnowledgeService:
    return KnowledgeService(kb_repo, MagicMock(), MagicMock(), MagicMock())


async def test_kb_rename_passes_kwargs() -> None:
    kb_id = uuid4()
    repo = MagicMock()
    repo.get = AsyncMock(return_value=SimpleNamespace(id=kb_id, name="old"))
    repo.update = _strict_update()

    result = await _kb_service(repo).update_knowledge_base(
        kb_id, name="New Name", description="d", metadata={"a": 1}
    )

    _assert_kwargs_only(
        repo.update, kb_id, name="New Name", slug="new-name", description="d", meta_data={"a": 1}
    )
    assert result.name == "New Name"


async def test_kb_rename_update_returns_none_raises() -> None:
    kb_id = uuid4()
    repo = MagicMock()
    repo.get = AsyncMock(return_value=SimpleNamespace(id=kb_id, name="old"))
    repo.update = AsyncMock(return_value=None)

    with pytest.raises(ValueError, match="not found"):
        await _kb_service(repo).update_knowledge_base(kb_id, name="x")


async def test_tool_service_update_passes_kwargs() -> None:
    tool_id, org_id = uuid4(), uuid4()
    tool = SimpleNamespace(id=tool_id, name="t", tool_type="knowledge", config={"k": 1})
    tool_repo = MagicMock()
    tool_repo.get = AsyncMock(return_value=tool)
    tool_repo.get_by_name = AsyncMock(return_value=None)
    tool_repo.update = _strict_update()
    svc = ToolService(tool_repo, MagicMock())
    svc.get_tool = AsyncMock(return_value=tool)  # type: ignore[method-assign]

    await svc.update_tool(tool_id, org_id, name="n", description="d", config={"z": 2})

    _assert_kwargs_only(
        tool_repo.update, tool_id, name="n", description="d", config={"k": 1, "z": 2}
    )


async def test_tool_service_update_returns_none_when_repo_returns_none() -> None:
    tool_id, org_id = uuid4(), uuid4()
    tool = SimpleNamespace(id=tool_id, name="t", tool_type="knowledge", config={})
    tool_repo = MagicMock()
    tool_repo.update = AsyncMock(return_value=None)
    svc = ToolService(tool_repo, MagicMock())
    svc.get_tool = AsyncMock(return_value=tool)  # type: ignore[method-assign]

    assert await svc.update_tool(tool_id, org_id, description="d") is None


def _route_fixtures():
    org_id, kb_id, tool_id = uuid4(), uuid4(), uuid4()
    now = datetime.now(timezone.utc)
    tool = SimpleNamespace(
        id=tool_id,
        name="t",
        description="old",
        tool_type="knowledge",
        knowledge_base_id=kb_id,
        config={"a": 1},
        organization_id=org_id,
        created_at=now,
        updated_at=now,
    )
    kb_repo = MagicMock()
    kb_repo.get = AsyncMock(return_value=SimpleNamespace(id=kb_id, organization_id=org_id))
    tool_repo = MagicMock()
    tool_repo.get = AsyncMock(return_value=tool)
    return org_id, kb_id, tool_id, tool, kb_repo, tool_repo


async def _call_route(org_id, kb_id, tool_id, kb_repo, tool_repo, body):
    with (
        patch.object(knowledge_routes, "KnowledgeBaseRepository", return_value=kb_repo),
        patch.object(knowledge_routes, "ToolRepository", return_value=tool_repo),
    ):
        return await knowledge_routes.update_tool(
            kb_id, tool_id, body, db=MagicMock(), user_data={"org_id": str(org_id)}
        )


async def test_kb_tool_update_route_passes_kwargs() -> None:
    org_id, kb_id, tool_id, tool, kb_repo, tool_repo = _route_fixtures()
    async def update(id, **kwargs):  # noqa: A002
        return SimpleNamespace(**{**tool.__dict__, **kwargs})

    tool_repo.update = AsyncMock(side_effect=update)
    body = knowledge_routes.ToolUpdate(description="new", config={"b": 2})

    resp = await _call_route(org_id, kb_id, tool_id, kb_repo, tool_repo, body)

    _assert_kwargs_only(tool_repo.update, tool_id, description="new", config={"a": 1, "b": 2})
    assert resp.description == "new"


async def test_kb_tool_update_route_404_when_update_returns_none() -> None:
    org_id, kb_id, tool_id, _tool, kb_repo, tool_repo = _route_fixtures()
    tool_repo.update = AsyncMock(return_value=None)
    body = knowledge_routes.ToolUpdate(description="new")

    with pytest.raises(HTTPException) as exc:
        await _call_route(org_id, kb_id, tool_id, kb_repo, tool_repo, body)

    assert exc.value.status_code == 404
