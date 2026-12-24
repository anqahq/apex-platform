"""Generic OpenAI-compatible provider for self-hosted and vendor-mirrored endpoints.

Use for any server that implements the OpenAI Chat Completions HTTP API, including:
Ollama (``http://host:11434/v1``), vLLM, LM Studio, LocalAI, Hugging Face TGI, etc.
"""

from conduit.core.protocols import Capabilities, ModelInfo
from conduit.providers.openai import OpenAIModel


class OpenAICompatibleModel(OpenAIModel):
    """Chat against an OpenAI-compatible ``base_url`` (e.g. ``.../v1``) with optional Bearer token."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str | None = None,
        timeout: float = 120.0,
    ) -> None:
        if not (base_url or "").strip():
            raise ValueError("base_url is required for OpenAICompatibleModel")
        super().__init__(api_key=api_key, model=model, base_url=base_url, timeout=timeout)

    def model_info(self) -> ModelInfo:
        return ModelInfo(
            provider="openai_compatible",
            model=self.model,
            capabilities=Capabilities(
                streaming=True,
                tool_calling=False,
                vision=False,
                json_mode=False,
                max_context=4096,
            ),
        )
