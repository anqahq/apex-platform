"""Ingest the corpus into a fresh knowledge base and measure retrieval."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID, uuid4

from apex.evals.retrieval.corpus import CORPUS
from apex.evals.retrieval.metrics import chunk_key, summarize
from apex.evals.retrieval.questions import QUESTIONS
from apex.ml.rag.embeddings import EmbeddingServiceLike
from apex.rag import Document
from apex.storage.vector_store import ApexVectorStore

TOP_K = 10


def corpus_documents() -> list[Document]:
    return [
        Document(content=text, metadata={"source": source, "chunk_index": str(index)})
        for source, chunks in CORPUS.items()
        for index, text in enumerate(chunks)
    ]


def labels() -> list[tuple[str, set[str]]]:
    return [(q, {chunk_key(source, index)}) for q, source, index in QUESTIONS]


async def ingest(
    store: ApexVectorStore, embedder: EmbeddingServiceLike, knowledge_base_id: UUID
) -> int:
    docs = corpus_documents()
    embeddings = await embedder.embed_documents([d.content for d in docs])
    await store.add_documents(docs, embeddings, knowledge_base_id=knowledge_base_id)
    return len(docs)


async def rank(
    store: ApexVectorStore,
    embedder: EmbeddingServiceLike,
    knowledge_base_id: UUID,
    question: str,
    k: int = TOP_K,
) -> list[str]:
    query = await embedder.embedding_model.embed_query(question)
    hits = await store.search_with_score(query, k=k, knowledge_base_id=knowledge_base_id, query_text=question)
    return [chunk_key(d.metadata["source"], d.metadata["chunk_index"]) for d, _ in hits]


async def evaluate(
    store: ApexVectorStore,
    embedder: EmbeddingServiceLike,
    *,
    knowledge_base_id: UUID | None = None,
    describe: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Ingest into a fresh KB (random id unless given) and return the report."""
    kb_id = knowledge_base_id or uuid4()
    chunks = await ingest(store, embedder, kb_id)
    pairs: Sequence[tuple[str, set[str]]] = labels()
    rankings = [(await rank(store, embedder, kb_id, q), rel) for q, rel in pairs]
    return {
        **(describe or {}),
        "search_mode": store.search_mode,
        "chunks": chunks,
        "questions": len(pairs),
        "metrics": {name: round(v, 4) for name, v in summarize(rankings).items()},
    }
