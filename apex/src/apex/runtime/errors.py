"""Error types raised by any AgentRuntime implementation."""


class RuntimeError_(Exception):
    """Base class for runtime failures."""


class RuntimeTimeout(RuntimeError_):
    """The run or a single call exceeded its deadline."""


class MaxIterationsExceeded(RuntimeError_):
    """The tool loop did not finish within ``max_iterations`` model calls."""

    def __init__(self, max_iterations: int) -> None:
        super().__init__(f"Agent exceeded max iterations ({max_iterations})")
        self.max_iterations = max_iterations


class ProviderError(RuntimeError_):
    """The model provider failed. ``retryable`` tells callers whether retrying may help."""

    def __init__(
        self,
        message: str,
        *,
        retryable: bool = False,
        status_code: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.status_code = status_code
        self.retry_after = retry_after


class ToolError(RuntimeError_):
    """A tool failed to run (bad arguments or an error inside the tool)."""

    def __init__(self, message: str, *, tool_name: str) -> None:
        super().__init__(message)
        self.tool_name = tool_name
