"""Tests for HTTP API tool config validation and parameter models."""

from unittest.mock import AsyncMock

import pytest

from apex.services.api_tool_service import (
    validate_api_tool_config,
    _parameters_model_from_schema,
)


def test_validate_api_tool_config_ok() -> None:
    validate_api_tool_config(
        {
            "method": "GET",
            "url": "https://example.com/api",
            "headers": {"X-Test": "1"},
            "parameters_schema": {
                "type": "object",
                "properties": {"q": {"type": "string", "description": "query"}},
                "required": ["q"],
            },
        }
    )


def test_validate_api_tool_config_rejects_bad_scheme() -> None:
    with pytest.raises(ValueError, match="http or https"):
        validate_api_tool_config({"method": "GET", "url": "ftp://x"})


def test_validate_api_tool_config_requires_url() -> None:
    with pytest.raises(ValueError, match="url"):
        validate_api_tool_config({"method": "GET"})


def test_parameters_model_builds_fields() -> None:
    M = _parameters_model_from_schema(
        {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "search"},
                "limit": {"type": "integer", "description": "max"},
            },
            "required": ["query"],
        },
        "test_tool",
    )
    m = M(query="hi", limit=3)
    assert m.model_dump(exclude_none=True) == {"query": "hi", "limit": 3}


def test_parameters_model_empty() -> None:
    M = _parameters_model_from_schema(None, "empty_tool")
    assert M().model_dump(exclude_none=True) == {}


async def _run_tool(method: str, replay: bool):
    from unittest.mock import MagicMock, patch

    from apex.services.api_tool_service import ApiToolService

    tool = MagicMock()
    tool.name, tool.description = "t", "d"
    tool.config = {"method": method, "url": "https://example.com/x"}
    spec = ApiToolService().create_tool_spec(tool, replay=replay)
    with patch("apex.services.api_tool_service.httpx.AsyncClient") as client:
        response = MagicMock(status_code=200, text="ok", headers={"content-type": "text/plain"})
        http = client.return_value.__aenter__.return_value
        http.get = http.request = http.delete = AsyncMock(return_value=response)
        return await spec.fn({}), http


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
async def test_replay_stubs_write_tools(method):
    result, http = await _run_tool(method, replay=True)
    assert result == {"status_code": None, "body": "not called during replay"}
    http.get.assert_not_awaited()


async def test_replay_still_runs_get_tools():
    result, _ = await _run_tool("GET", replay=True)
    assert result["status_code"] == 200


async def test_write_tools_run_outside_replay():
    result, _ = await _run_tool("POST", replay=False)
    assert result["status_code"] == 200
