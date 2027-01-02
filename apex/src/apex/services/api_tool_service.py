"""Build runtime tool specs from org-defined HTTP API tool configs."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, ConfigDict, Field, create_model

from apex.models.tool import Tool as ToolModel
from apex.runtime import ToolError, ToolSpec
from apex.runtime.tools import make_tool_spec

logger = logging.getLogger(__name__)

REPLAY_STUB_MESSAGE = "not called during replay"
ALLOWED_HTTP_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE"})


def validate_api_tool_config(config: dict) -> None:
    if not isinstance(config, dict):
        raise ValueError("API tool config must be a JSON object")
    url = config.get("url")
    if not url or not isinstance(url, str) or not url.strip():
        raise ValueError("API tool config requires non-empty string 'url'")
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise ValueError("API tool 'url' must use http or https")
    method = config.get("method")
    if not method or not isinstance(method, str):
        raise ValueError("API tool config requires string 'method' (GET, POST, …)")
    if method.upper().strip() not in ALLOWED_HTTP_METHODS:
        raise ValueError(
            f"API tool 'method' must be one of: {', '.join(sorted(ALLOWED_HTTP_METHODS))}"
        )
    headers = config.get("headers")
    if headers is not None and not isinstance(headers, dict):
        raise ValueError("API tool 'headers' must be an object of string keys to string values")
    if headers:
        for k, v in headers.items():
            if not isinstance(k, str) or not isinstance(v, str):
                raise ValueError("API tool 'headers' keys and values must be strings")
    ps = config.get("parameters_schema")
    if ps is not None:
        if not isinstance(ps, dict):
            raise ValueError("API tool 'parameters_schema' must be a JSON object")
        if ps.get("type") and ps.get("type") != "object":
            raise ValueError("API tool 'parameters_schema.type' must be 'object'")
        props = ps.get("properties")
        if props is not None and not isinstance(props, dict):
            raise ValueError("API tool 'parameters_schema.properties' must be an object")


def _json_type_to_python(prop_spec: dict) -> Any:
    jt = prop_spec.get("type", "string")
    if jt == "string":
        return str
    if jt == "integer":
        return int
    if jt == "number":
        return float
    if jt == "boolean":
        return bool
    if jt == "array":
        return list[Any]
    if jt == "object":
        return dict[str, Any]
    return str


class _ApiToolParamsBase(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _parameters_model_from_schema(
    parameters_schema: Optional[dict],
    model_name: str,
) -> type[BaseModel]:
    safe_name = re.sub(r"[^a-zA-Z0-9_]", "_", model_name) or "ApiToolParams"
    if not safe_name[0].isalpha():
        safe_name = f"M_{safe_name}"

    schema = parameters_schema or {"type": "object", "properties": {}}
    if schema.get("type") not in (None, "object"):
        raise ValueError("parameters_schema must describe type 'object'")
    props = schema.get("properties") or {}
    if not isinstance(props, dict):
        raise ValueError("parameters_schema.properties must be an object")

    if not props:

        class EmptyApiToolParams(_ApiToolParamsBase):
            pass

        return EmptyApiToolParams

    required = set(schema.get("required") or [])
    field_defs: dict[str, Any] = {}
    for pname, pspec in props.items():
        if not isinstance(pname, str) or not pname.isidentifier():
            raise ValueError(
                f"Invalid parameters_schema property name {pname!r}: "
                "use a valid Python identifier (e.g. snake_case)"
            )
        if not isinstance(pspec, dict):
            raise ValueError(f"parameters_schema.properties.{pname} must be an object")
        base_ann = _json_type_to_python(pspec)
        desc = str(pspec.get("description", "") or "")
        nullable = pspec.get("nullable") is True
        if pname in required:
            ann = base_ann | None if nullable else base_ann
            field_defs[pname] = (ann, Field(..., description=desc))
        else:
            field_defs[pname] = (base_ann | None, Field(default=None, description=desc))

    return create_model(safe_name, __base__=_ApiToolParamsBase, **field_defs)


def _truncate_body(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + f"\n… [truncated, {len(text) - max_chars} more chars]"


class ApiToolService:
    """Factory for HTTP tools stored in the database (tool_type='api')."""

    def create_tool_spec(self, tool_model: ToolModel, replay: bool = False) -> ToolSpec:
        cfg = tool_model.config or {}
        validate_api_tool_config(cfg)

        method = str(cfg["method"]).upper().strip()
        url = str(cfg["url"]).strip()
        headers = {str(k): str(v) for k, v in (cfg.get("headers") or {}).items()}
        timeout = float(cfg.get("timeout_seconds", 30))
        max_body = int(cfg.get("max_response_chars", 48_000))
        params_model = _parameters_model_from_schema(
            cfg.get("parameters_schema"),
            tool_model.name,
        )

        async def execute(params: BaseModel) -> dict[str, Any]:
            if replay and method != "GET":
                return {"status_code": None, "body": REPLAY_STUB_MESSAGE}
            payload = params.model_dump(exclude_none=True)
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    if method == "GET":
                        response = await client.get(url, params=payload, headers=headers or None)
                    elif method in ("POST", "PUT", "PATCH"):
                        response = await client.request(
                            method,
                            url,
                            json=payload,
                            headers=headers or None,
                        )
                    elif method == "DELETE":
                        response = await client.delete(
                            url,
                            params=payload if payload else None,
                            headers=headers or None,
                        )
                    else:
                        raise ToolError(
                            f"Unsupported HTTP method: {method}",
                            tool_name=tool_model.name,
                        )
            except httpx.HTTPError as e:
                logger.warning("API tool %s HTTP error: %s", tool_model.name, e)
                raise ToolError(
                    f"HTTP request failed: {e}",
                    tool_name=tool_model.name,
                ) from e

            ct = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
            raw_text = response.text
            body: Any
            if "application/json" in ct:
                try:
                    body = response.json()
                except json.JSONDecodeError:
                    body = _truncate_body(raw_text, max_body)
            else:
                body = _truncate_body(raw_text, max_body)

            return {
                "status_code": response.status_code,
                "body": body,
            }

        return make_tool_spec(
            name=tool_model.name,
            description=tool_model.description,
            parameters=params_model,
            fn=execute,
        )
