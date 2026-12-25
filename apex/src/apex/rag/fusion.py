"""Reciprocal rank fusion of ranked id lists."""

from collections.abc import Hashable, Sequence

RRF_K = 60


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[Hashable]], *, k: int = RRF_K
) -> list[tuple[Hashable, float]]:
    """Merge best-first rankings: score(id) = sum over lists of 1 / (k + rank), rank from 1.

    Returns (id, score) best first; ties keep first-seen order.
    """
    scores: dict[Hashable, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(dict.fromkeys(ranking), start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
