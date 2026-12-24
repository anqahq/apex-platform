"""Embedding service wrapper."""

import logging
from typing import Any, Protocol

from conduit.rag import EmbeddingModel

from apex.ml.rag.huggingface_provider import HuggingFaceProvider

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

    def __init__(self, model_name: str = "all-MiniLM-L6-v2", batch_size: int = 32):
        """Initialize embedding service.

        Args:
            model_name: HuggingFace model name for embeddings
            batch_size: Batch size for embedding operations
        """
        self.provider = HuggingFaceProvider(model_name, batch_size)
        self.embedding_model = EmbeddingModel(self.provider)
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


def create_embedding_service(
    provider: str, model_name: str, batch_size: int, environment: str
) -> EmbeddingServiceLike:
    """Build the configured embedding service; the fake one is only allowed in the test env."""
    if provider == "fake":
        if environment != "test":
            raise ValueError("The fake embedding provider is only available when ENVIRONMENT=test")
        from apex.ml.rag.fake_embeddings import FakeEmbeddingService

        return FakeEmbeddingService()
    if provider != "huggingface":
        raise ValueError(f"Unsupported embedding provider: {provider}")
    return EmbeddingService(model_name=model_name, batch_size=batch_size)


def create_embedding_service_from_settings() -> EmbeddingServiceLike:
    from apex.core.config import settings

    return create_embedding_service(
        settings.embedding_provider,
        settings.embedding_model,
        settings.embedding_batch_size,
        settings.environment,
    )
