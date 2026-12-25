"""Classify embedding failures: transient ones are retried by the job queue."""

import asyncio

import httpx
from sqlalchemy.exc import InterfaceError, OperationalError

from apex.ml.rag.openai_compatible_embeddings import EmbeddingDimensionError

TRANSIENT_STATUS = frozenset({408, 425, 429})


def is_transient_embedding_error(exc: BaseException) -> bool:
    """Transport errors, timeouts, HTTP 5xx/408/425/429 and lost database connections."""
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        return status >= 500 or status in TRANSIENT_STATUS
    return isinstance(
        exc,
        (httpx.TransportError, asyncio.TimeoutError, OSError, OperationalError, InterfaceError),
    )


def embedding_failure_message(exc: BaseException) -> str:
    """Generic, user-visible message per error class; the detail belongs in the log."""
    if isinstance(exc, EmbeddingDimensionError):
        return "Embedding dimension mismatch: check EMBEDDING_DIMENSION and the embedding model"
    if is_transient_embedding_error(exc):
        return "Embedding service unavailable; retries exhausted"
    if isinstance(exc, httpx.HTTPStatusError):
        return "Embedding service rejected the request"
    return "Embedding failed"
