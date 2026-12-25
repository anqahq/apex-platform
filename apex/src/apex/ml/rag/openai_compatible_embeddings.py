"""Embeddable backed by an OpenAI-compatible ``POST {base_url}/embeddings`` endpoint."""

import asyncio
import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

RETRYABLE_STATUS = frozenset({408, 409, 425, 429, 500, 502, 503, 504})


class EmbeddingDimensionError(ValueError):
    """The embedding service returned vectors of the wrong length (configuration error)."""


def check_dimensions(vectors: list[list[float]], dimension: int) -> list[list[float]]:
    bad = {len(v) for v in vectors if len(v) != dimension}
    if bad:
        raise EmbeddingDimensionError(
            f"Embedding service returned vectors of length {sorted(bad)}, "
            f"expected EMBEDDING_DIMENSION={dimension}"
        )
    return vectors


def parse_embeddings_response(payload: dict[str, Any], expected: int) -> list[list[float]]:
    data = sorted(payload.get("data") or [], key=lambda item: item.get("index", 0))
    vectors = [[float(x) for x in item["embedding"]] for item in data]
    if len(vectors) != expected:
        raise ValueError(f"Embedding service returned {len(vectors)} vectors for {expected} inputs")
    return vectors


class OpenAICompatibleEmbeddable:
    """Implements ``Embeddable``: batches, timeouts, retries and dimension checks."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        dimension: int,
        api_key: str | None = None,
        batch_size: int = 32,
        timeout: float = 30.0,
        max_retries: int = 3,
        retry_backoff: float = 0.5,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.model = model
        self.dimension = dimension
        self.batch_size = max(1, batch_size)
        self.max_retries = max_retries
        self.retry_backoff = retry_backoff
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"), headers=headers, timeout=timeout, transport=transport
        )

    async def _post(self, batch: list[str]) -> list[list[float]]:
        last: Exception | None = None
        for attempt in range(self.max_retries + 1):
            if attempt:
                await asyncio.sleep(self.retry_backoff * 2 ** (attempt - 1))
            try:
                response = await self._client.post(
                    "/embeddings", json={"model": self.model, "input": batch}
                )
                if response.status_code in RETRYABLE_STATUS:
                    last = httpx.HTTPStatusError(
                        f"HTTP {response.status_code}", request=response.request, response=response
                    )
                    continue
                response.raise_for_status()
                return parse_embeddings_response(response.json(), len(batch))
            except httpx.TransportError as exc:
                last = exc
        assert last is not None
        raise last

    async def embed(
        self, texts: str | list[str], options: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        items = [texts] if isinstance(texts, str) else list(texts)
        out: list[list[float]] = []
        for i in range(0, len(items), self.batch_size):
            out.extend(check_dimensions(await self._post(items[i : i + self.batch_size]), self.dimension))
        return {"embeddings": out}

    async def aclose(self) -> None:
        await self._client.aclose()
