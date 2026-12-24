"""Tests for HTTP API tool config validation and parameter models."""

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
