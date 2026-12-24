"""Azure OpenAI — chat completions via deployment URL and ``api-key`` header (REST, not OpenAI.com)."""

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from conduit.core.protocols import Capabilities, ModelInfo
from conduit.errors import AuthenticationError, ProviderError, RateLimitError
from conduit.providers.openai import OpenAIModel
from conduit.schema.messages import Message
from conduit.schema.options import ChatOptions
from conduit.schema.responses import Response


class AzureOpenAIModel(OpenAIModel):
    """``model`` is the Azure **deployment name**; ``azure_endpoint`` is the resource URL (no path)."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        azure_endpoint: str,
        api_version: str = "2024-02-01",
        timeout: float = 60.0,
    ) -> None:
        super().__init__(api_key=api_key, model=model, base_url=azure_endpoint, timeout=timeout)
        self.azure_endpoint = azure_endpoint.rstrip("/")
        self.api_version = api_version

    def _azure_url(self) -> str:
        return f"{self.azure_endpoint}/openai/deployments/{self.model}/chat/completions?api-version={self.api_version}"

    def _azure_headers(self) -> dict[str, str]:
        return {"Content-Type": "application/json", "api-key": self.api_key or ""}

    def _azure_payload_base(self, messages: list[Message]) -> dict[str, Any]:
        """Azure infers model from the deployment path; do not send ``model`` in the JSON body."""
        return {"messages": [self._transform_message(msg) for msg in messages]}

    async def chat(self, messages: list[Message], options: ChatOptions | None = None) -> Response:
        opts = options or ChatOptions()  # type: ignore[call-arg]

        payload: dict[str, Any] = self._azure_payload_base(messages)

        if opts.temperature is not None:
            payload["temperature"] = opts.temperature
        if opts.max_tokens is not None:
            payload["max_tokens"] = opts.max_tokens
        if opts.top_p is not None:
            payload["top_p"] = opts.top_p
        if opts.stop is not None:
            payload["stop"] = opts.stop
        if opts.tools is not None:
            payload["tools"] = opts.tools
        if opts.tool_choice is not None:
            payload["tool_choice"] = opts.tool_choice
        if opts.response_format is not None:
            payload["response_format"] = opts.response_format

        try:
            response = await self.client.post(
                self._azure_url(),
                json=payload,
                headers=self._azure_headers(),
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            self._handle_http_error(e)
        except httpx.RequestError as e:
            raise ProviderError(f"Request failed: {str(e)}", provider="azure_openai") from e

        data = response.json()
        return self._parse_response(data)

    async def stream(  # type: ignore[override]
        self, messages: list[Message], options: ChatOptions | None = None
    ) -> AsyncIterator[dict[str, Any]]:
        opts = options or ChatOptions()  # type: ignore[call-arg]

        payload: dict[str, Any] = {**self._azure_payload_base(messages), "stream": True}

        if opts.temperature is not None:
            payload["temperature"] = opts.temperature
        if opts.max_tokens is not None:
            payload["max_tokens"] = opts.max_tokens
        if opts.top_p is not None:
            payload["top_p"] = opts.top_p
        if opts.stop is not None:
            payload["stop"] = opts.stop
        if opts.tools is not None:
            payload["tools"] = opts.tools
        if opts.tool_choice is not None:
            payload["tool_choice"] = opts.tool_choice

        try:
            async with self.client.stream(
                "POST",
                self._azure_url(),
                json=payload,
                headers=self._azure_headers(),
            ) as response:
                response.raise_for_status()

                line_iter = response.aiter_lines()
                try:
                    async for line in line_iter:
                        if not line.strip():
                            continue
                        if line.startswith("data: "):
                            data = line[6:].strip()
                            if data == "[DONE]":
                                break

                            try:
                                event_data = json.loads(data)
                                event = self._parse_stream_event(event_data)
                                if event:
                                    yield event
                            except json.JSONDecodeError:
                                continue
                finally:
                    await line_iter.aclose()
        except httpx.HTTPStatusError as e:
            self._handle_http_error(e)
        except httpx.RequestError as e:
            raise ProviderError(f"Stream request failed: {str(e)}", provider="azure_openai") from e

    def model_info(self) -> ModelInfo:
        return ModelInfo(
            provider="azure_openai",
            model=self.model,
            capabilities=Capabilities(
                streaming=True,
                tool_calling=True,
                vision=False,
                json_mode=True,
                max_context=self._get_context_window(),
            ),
        )

    def _handle_http_error(self, error: httpx.HTTPStatusError) -> None:
        status_code = error.response.status_code

        if status_code == 401:
            raise AuthenticationError(
                "Invalid API key", provider="azure_openai", status_code=status_code
            )
        if status_code == 429:
            retry_after = None
            if "retry-after" in error.response.headers:
                try:
                    retry_after = float(error.response.headers["retry-after"])
                except ValueError:
                    pass
            raise RateLimitError(
                "Rate limit exceeded", retry_after=retry_after, provider="azure_openai"
            )

        error_msg = f"API error: {status_code}"
        try:
            error_data = error.response.json()
            if "error" in error_data:
                err = error_data["error"]
                if isinstance(err, dict):
                    error_msg = err.get("message", error_msg)
                elif isinstance(err, str):
                    error_msg = err
        except Exception:
            pass

        raise ProviderError(error_msg, provider="azure_openai", status_code=status_code)
