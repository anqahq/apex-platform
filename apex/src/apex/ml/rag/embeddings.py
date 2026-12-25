"""Embedding service wrapper."""

import logging
from functools import lru_cache
from typing import Any, Protocol

from apex.ml.rag.huggingface_provider import HuggingFaceProvider
from apex.ml.rag.openai_compatible_embeddings import (
    EmbeddingDimensionError,
    OpenAICompatibleEmbeddable,
)
from apex.rag import EmbeddingModel

logger = logging.getLogger(__name__)


class EmbeddingModelLike(Protocol):
    """The query/document embedding calls retrievers make."""

    async def embed_query(self, text: str) -> list[float]: ...

    async def embed_texts(
        self, texts: list[str], *, batch_size: int | None = None
    ) -> list[list[float]]: ...


class EmbeddingServiceLike(Protocol):
    """Public surface callers use; satisfied by EmbeddingService and the test fake."""

    @property
    def embedding_model(self) -> EmbeddingModelLike: ...

    async def embed(self, texts: str | list[str]) -> dict[str, Any]: ...

    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...


class EmbeddingService:
    """Service for generating embeddings."""

    def __init__(
        self,
        model_name: str = "all-MiniLM-L6-v2",
        batch_size: int = 32,
        provider: Any = None,
        query_prefix: str = "",
    ):
        """Initialize embedding service.

        Args:
            model_name: HuggingFace model name for embeddings
            batch_size: Batch size for embedding operations
        """
        self.provider = provider or HuggingFaceProvider(model_name, batch_size)
        self.embedding_model = EmbeddingModel(self.provider, query_prefix)
        logger.info(f"Initialized embedding service with model: {model_name}")

    async def embed(self, texts: str | list[str]) -> dict[str, Any]:
        """Generate embeddings for text(s).

        Args:
            texts: Single text string or list of text strings

        Returns:
            Dictionary with 'embeddings' key
        """
        if isinstance(texts, str):
            # Single text - use embed_query
            embedding = await self.embedding_model.embed_query(texts)
            return {"embeddings": [embedding]}
        else:
            # List of texts - use embed_texts
            embeddings = await self.embedding_model.embed_texts(texts)
            return {"embeddings": embeddings}

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Generate embeddings for multiple documents.

        Args:
            texts: List of text strings

        Returns:
            List of embedding vectors
        """
        return await self.embedding_model.embed_texts(texts)


LOCAL_PROVIDERS = frozenset({"local", "huggingface"})


def create_embedding_service(
    provider: str,
    model_name: str,
    batch_size: int,
    environment: str,
    *,
    base_url: str = "",
    api_key: str | None = None,
    dimension: int = 384,
    query_prefix: str = "",
) -> EmbeddingServiceLike:
    """Build the configured embedding service; the fake one is only allowed in the test env."""
    if provider == "fake":
        if environment != "test":
            raise ValueError("The fake embedding provider is only available when ENVIRONMENT=test")
        from apex.ml.rag.fake_embeddings import FakeEmbeddingService

        return FakeEmbeddingService()
    if provider == "openai_compatible":
        if not base_url:
            raise ValueError("EMBEDDING_BASE_URL is required for EMBEDDING_PROVIDER=openai_compatible")
        return EmbeddingService(
            model_name=model_name,
            batch_size=batch_size,
            query_prefix=query_prefix,
            provider=OpenAICompatibleEmbeddable(
                base_url=base_url,
                model=model_name,
                dimension=dimension,
                api_key=api_key or None,
                batch_size=batch_size,
            ),
        )
    if provider not in LOCAL_PROVIDERS:
        raise ValueError(f"Unsupported embedding provider: {provider}")
    return EmbeddingService(model_name=model_name, batch_size=batch_size, query_prefix=query_prefix)


@lru_cache(maxsize=4)
def _cached_service(
    provider: str,
    model_name: str,
    batch_size: int,
    environment: str,
    base_url: str,
    api_key: str,
    dimension: int,
    query_prefix: str,
) -> EmbeddingServiceLike:
    return create_embedding_service(
        provider,
        model_name,
        batch_size,
        environment,
        base_url=base_url,
        api_key=api_key,
        dimension=dimension,
        query_prefix=query_prefix,
    )


def create_embedding_service_from_settings() -> EmbeddingServiceLike:
    """Process-wide instance per settings, so the local model loads once."""
    from apex.core.config import settings

    return _cached_service(
        settings.embedding_provider,
        settings.embedding_model,
        settings.embedding_batch_size,
        settings.environment,
        settings.embedding_base_url,
        settings.embedding_api_key,
        settings.embedding_dimension,
        settings.embedding_query_prefix,
    )


async def probe_embedding_dimension(service: EmbeddingServiceLike, dimension: int) -> None:
    """Embed once and require the configured length (raises EmbeddingDimensionError)."""
    result = await service.embed("warmup")
    for vector in result["embeddings"]:
        if len(vector) != dimension:
            raise EmbeddingDimensionError(
                f"Embedding model returned length {len(vector)}, expected EMBEDDING_DIMENSION={dimension}"
            )
