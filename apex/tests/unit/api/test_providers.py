"""Unit tests for shared knowledge dependencies."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from apex.api.providers import get_owned_knowledge_base


def _repo(kb):
    repo = MagicMock()
    repo.get = AsyncMock(return_value=kb)
    return repo


async def test_returns_own_kb() -> None:
    org_id = uuid4()
    kb = SimpleNamespace(id=uuid4(), organization_id=org_id)

    result = await get_owned_knowledge_base(kb.id, _repo(kb), {"org_id": str(org_id)})

    assert result is kb


async def test_other_orgs_kb_is_404() -> None:
    kb = SimpleNamespace(id=uuid4(), organization_id=uuid4())

    with pytest.raises(HTTPException) as exc:
        await get_owned_knowledge_base(kb.id, _repo(kb), {"org_id": str(uuid4())})

    assert exc.value.status_code == 404


async def test_missing_kb_is_404() -> None:
    with pytest.raises(HTTPException) as exc:
        await get_owned_knowledge_base(uuid4(), _repo(None), {"org_id": str(uuid4())})

    assert exc.value.status_code == 404
