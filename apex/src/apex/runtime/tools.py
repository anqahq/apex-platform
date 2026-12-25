"""Build runtime ``ToolSpec``s from a pydantic parameters model and a typed async function."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from apex.runtime.contract import ToolSpec
from apex.runtime.errors import ToolError

P = TypeVar("P", bound=BaseModel)


def make_tool_spec(
    *,
    name: str,
    description: str,
    parameters: type[P],
    fn: Callable[[P], Awaitable[Any]],
) -> ToolSpec:
    """Validate the arguments dict against ``parameters``, run ``fn``, wrap failures in ToolError."""

    async def run(arguments: dict[str, Any]) -> Any:
        try:
            params = parameters(**arguments)
        except ValidationError as e:
            raise ToolError(f"Invalid arguments for tool '{name}': {e}", tool_name=name) from e
        try:
            return await fn(params)
        except Exception as e:
            raise ToolError(f"Error executing tool '{name}': {e}", tool_name=name) from e

    return ToolSpec(
        name=name,
        description=description,
        input_schema=parameters.model_json_schema(),
        fn=run,
    )
