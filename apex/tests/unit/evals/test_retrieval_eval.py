import pytest

from apex.evals.retrieval import __main__ as cli
from apex.evals.retrieval.corpus import CORPUS
from apex.evals.retrieval.harness import evaluate
from apex.evals.retrieval.metrics import chunk_key, recall_at_k, reciprocal_rank, summarize
from apex.evals.retrieval.questions import QUESTIONS
from apex.ml.rag.fake_embeddings import FakeEmbeddingService
from apex.rag import MemoryVectorStore
from apex.storage.vector_store import ApexVectorStore


def test_recall_at_k():
    ranked = ["a", "b", "c"]
    assert recall_at_k(ranked, {"a"}, 1) == 1.0
    assert recall_at_k(ranked, {"c"}, 1) == 0.0
    assert recall_at_k(ranked, {"c"}, 5) == 1.0
    assert recall_at_k(ranked, {"a", "z"}, 5) == 0.5


def test_reciprocal_rank():
    assert reciprocal_rank(["a", "b", "c"], {"b"}) == 0.5
    assert reciprocal_rank(["a", "b", "c"], {"x"}) == 0.0


def test_summarize_hand_made_ranking():
    result = summarize([(["a", "b"], {"a"}), (["x", "y", "z", "w", "v", "a"], {"a"}), (["q"], {"a"})])
    assert result["recall@1"] == pytest.approx(1 / 3)
    assert result["recall@5"] == pytest.approx(1 / 3)
    assert result["mrr"] == pytest.approx((1 + 1 / 6 + 0) / 3)


def test_labels_point_to_existing_chunks_and_size_is_in_range():
    keys = {chunk_key(s, i) for s, chunks in CORPUS.items() for i in range(len(chunks))}
    assert 10 <= len(CORPUS) <= 20
    assert 40 <= len(QUESTIONS) <= 60
    assert all(chunk_key(s, i) in keys for _, s, i in QUESTIONS)


async def test_evaluate_with_fake_embeddings_reports_metadata():
    report = await evaluate(
        ApexVectorStore(MemoryVectorStore()),
        FakeEmbeddingService(),
        describe={"embedding_provider": "fake", "store": "memory"},
    )
    assert report["search_mode"] == "vector"
    assert report["questions"] == len(QUESTIONS)
    assert set(report["metrics"]) == {"recall@1", "recall@5", "mrr"}
    assert all(0.0 <= v <= 1.0 for v in report["metrics"].values())


def test_fake_embedding_cannot_write_baseline():
    with pytest.raises(SystemExit):
        cli.check_args("fake", True)
    cli.check_args("fake", False)
    cli.check_args("configured", True)
