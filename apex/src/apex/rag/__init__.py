"""Apex-owned RAG building blocks: documents, splitting, embeddings, stores, retrieval."""

from apex.rag.document import Document
from apex.rag.embeddings import Embeddable, EmbeddingModel
from apex.rag.fusion import RRF_K, reciprocal_rank_fusion
from apex.rag.retrieval import (
    DEFAULT_TEMPLATE,
    RetrievalResult,
    Retriever,
    VectorRetriever,
    build_prompt,
    format_context,
)
from apex.rag.splitter import split_document, split_text
from apex.rag.stores import MemoryVectorStore, VectorStore, cosine_similarity

__all__ = [
    "DEFAULT_TEMPLATE", "Document", "Embeddable", "EmbeddingModel", "MemoryVectorStore",
    "RRF_K", "RetrievalResult", "Retriever", "VectorRetriever", "VectorStore", "build_prompt",
    "cosine_similarity", "format_context", "reciprocal_rank_fusion", "split_document", "split_text",
]
