import pytest

from apex.rag import (
    Document,
    EmbeddingModel,
    MemoryVectorStore,
    RetrievalResult,
    VectorRetriever,
    build_prompt,
    format_context,
)


async def test_memory_store_ranks_filters_and_deletes() -> None:
    store = MemoryVectorStore()
    docs = [
        Document("a", {"kb": "1"}),
        Document("b", {"kb": "2"}),
        Document("c", {"kb": "1"}),
    ]
    ids = await store.add_documents(docs, [[1.0, 0.0], [0.0, 1.0], [0.9, 0.1]])
    assert len(store) == 3

    ranked = await store.similarity_search_with_score([1.0, 0.0], k=2)
    assert [d.content for d, _ in ranked] == ["a", "c"]

    filtered = await store.similarity_search([1.0, 0.0], k=5, filter={"kb": "2"})
    assert [d.content for d in filtered] == ["b"]

    assert await store.delete(ids[:1]) is True
    assert len(store) == 2


async def test_memory_store_length_mismatch() -> None:
    with pytest.raises(ValueError):
        await MemoryVectorStore().add_documents([Document("a")], [])


def test_document_requires_content() -> None:
    with pytest.raises(ValueError):
        Document("")


class _Embeddable:
    async def embed(self, texts, options=None):
        items = [texts] if isinstance(texts, str) else texts
        return {"embeddings": [[float(len(t)), 1.0] for t in items]}


async def test_embedding_model_and_vector_retriever() -> None:
    model = EmbeddingModel(_Embeddable())
    assert await model.embed_query("abc") == [3.0, 1.0]
    assert await model.embed_texts(["a", "bb", "ccc"], batch_size=2) == [[1.0, 1.0], [2.0, 1.0], [3.0, 1.0]]
    assert await model.embed_texts([]) == []

    store = MemoryVectorStore()
    docs = [Document("x"), Document("yy")]
    await store.add_documents(docs, await model.embed_texts(["x", "yy"]))
    results = await VectorRetriever(store, model).retrieve("yy", k=1)
    assert [r.document.content for r in results] == ["yy"]


def test_format_context_and_prompt() -> None:
    assert format_context([]) == "No relevant context found."
    results = [RetrievalResult(Document("one"), 0.9), RetrievalResult(Document("two"), 0.5)]
    assert format_context(results) == "[1] one\n\n---\n\n[2] two"
    assert build_prompt("{context}|{question}", results, "q?") == "[1] one\n\n---\n\n[2] two|q?"
