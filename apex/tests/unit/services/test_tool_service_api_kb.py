"""API tools carry free-form headers, so they cannot be linked to a knowledge base
(whose tools are listed to knowledge:view callers without tools:view)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from apex.core.exceptions import ValidationError
from apex.services.tool_service import ToolService

ORG, KB = uuid4(), uuid4()


def _service() -> ToolService:
    tools = AsyncMock()
    tools.get_by_name = AsyncMock(return_value=None)
    kbs = AsyncMock()
    kbs.get = AsyncMock(return_value=SimpleNamespace(id=KB, organization_id=ORG))
    return ToolService(tool_repo=tools, knowledge_base_repo=kbs)


@pytest.mark.asyncio
async def test_api_tool_cannot_be_linked_to_a_knowledge_base():
    svc = _service()
    with pytest.raises(ValidationError):
        await svc.create_tool(ORG, "t", "d", "api", knowledge_base_id=KB, config={"url": "https://example.com"})
    svc.tool_repo.create.assert_not_called()


@pytest.mark.asyncio
async def test_rag_tool_can_still_be_linked_to_a_knowledge_base():
    svc = _service()
    await svc.create_tool(ORG, "t", "d", "rag", knowledge_base_id=KB, config={})
    svc.tool_repo.create.assert_awaited_once()
