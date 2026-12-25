"""Optional cross-encoder rerank of fused results (TEI ``POST /rerank``)."""

import logging
from typing import Any, Protocol

import httpx

from apex.rag.document import Document

logger = logging.getLogger(__name__)


class Reranker(Protocol):
    async def rerank(self, query: str, texts: list[str]) -> list[float]:
        """Relevance score per text, same order as ``texts``."""
        ...


def parse_rerank_response(payload: Any, expected: int) -> list[float]:
    scores: list[float | None] = [None] * expected
    for item in payload:
        scores[int(item["index"])] = float(item["score"])
    if any(s is None for s in scores):
        raise ValueError(f"Reranker returned scores for {sum(s is not None for s in scores)} of {expected} texts")
    return [float(s) for s in scores if s is not None]


class TEIReranker:
    def __init__(
        self,
        *,
        base_url: str,
        model: str = "",
        timeout: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.model = model
        self._client = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout, transport=transport)

    async def rerank(self, query: str, texts: list[str]) -> list[float]:
        response = await self._client.post("/rerank", json={"query": query, "texts": texts})
        response.raise_for_status()
        return parse_rerank_response(response.json(), len(texts))

    async def close(self) -> None:
        await self._client.aclose()


def reorder_by_scores(
    results: list[tuple[Document, float]], scores: list[float]
) -> list[tuple[Document, float]]:
    """Pair each result's document with its reranker score, best first (stable)."""
    return sorted(((d, s) for (d, _), s in zip(results, scores)), key=lambda p: p[1], reverse=True)


async def rerank_results(
    reranker: Reranker | None,
    query: str | None,
    results: list[tuple[Document, float]],
    *,
    k: int,
    top_n: int,
) -> list[tuple[Document, float]]:
    """Rerank the top ``top_n`` fused results; any failure falls back to the fused order."""
    if reranker is None or not query or len(results) < 2:
        return results[:k]
    head = results[: max(top_n, 1)]
    try:
        scores = await reranker.rerank(query, [d.content for d, _ in head])
        if len(scores) != len(head):
            raise ValueError(f"expected {len(head)} scores, got {len(scores)}")
    except Exception as exc:
        logger.warning("Reranker failed, using fused order: %s", exc)
        return results[:k]
    return [*reorder_by_scores(head, scores), *results[len(head) :]][:k]
