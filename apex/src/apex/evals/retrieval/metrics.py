"""Pure ranking metrics over chunk keys."""

from collections.abc import Sequence


def chunk_key(source: str, chunk_index: int | str) -> str:
    return f"{source}#{chunk_index}"


def recall_at_k(ranked: Sequence[str], relevant: set[str], k: int) -> float:
    """Fraction of relevant keys found in the top ``k`` of the ranking."""
    if not relevant:
        raise ValueError("relevant must not be empty")
    return len(set(ranked[:k]) & relevant) / len(relevant)


def reciprocal_rank(ranked: Sequence[str], relevant: set[str]) -> float:
    return next((1.0 / i for i, key in enumerate(ranked, start=1) if key in relevant), 0.0)


def summarize(rankings: Sequence[tuple[Sequence[str], set[str]]]) -> dict[str, float]:
    """Mean recall@1, recall@5 and MRR over (ranked keys, relevant keys) pairs."""
    n = len(rankings)
    if n == 0:
        raise ValueError("no rankings")
    return {
        "recall@1": sum(recall_at_k(r, rel, 1) for r, rel in rankings) / n,
        "recall@5": sum(recall_at_k(r, rel, 5) for r, rel in rankings) / n,
        "mrr": sum(reciprocal_rank(r, rel) for r, rel in rankings) / n,
    }
