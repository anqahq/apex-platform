"""Weak spot clustering: group low-scoring conversations by embedding similarity."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import numpy as np
from sklearn.cluster import KMeans

from apex.ml.rag.embeddings import EmbeddingServiceLike
from apex.repositories.evaluation_repository import EvaluationScoreRepository

logger = logging.getLogger(__name__)

_MIN_TO_CLUSTER = 3
_DEFAULT_THRESHOLD = 3.0
_MAX_CLUSTERS = 8


def _messages_to_preview(messages: list[dict[str, Any]]) -> str:
    """Build a short embeddable text from conversation messages."""
    parts = []
    for msg in messages[:6]:
        role = msg.get("role", "")
        content = msg.get("content", "")
        if not isinstance(content, str):
            continue
        text = content.strip()[:300]
        if text and role in ("user", "assistant"):
            parts.append(f"{role}: {text}")
    return " | ".join(parts) or "empty conversation"


@dataclass
class WeakSpotItem:
    score_id: str
    saved_conversation_id: str
    label: str
    avg_score: float
    preview_text: str


@dataclass
class WeakSpotCluster:
    cluster_id: int
    size: int
    avg_score: float
    theme: str
    items: list[WeakSpotItem]


@dataclass
class WeakSpotResult:
    clusters: list[WeakSpotCluster]
    total_weak_scores: int
    threshold: float
    note: str | None = None


class WeakSpotService:
    def __init__(
        self,
        score_repo: EvaluationScoreRepository,
        embedding_service: EmbeddingServiceLike,
    ):
        self.score_repo = score_repo
        self.embedding_service = embedding_service

    async def cluster(
        self,
        org_id: UUID,
        agent_id: UUID | None = None,
        days: int = 30,
        threshold: float = _DEFAULT_THRESHOLD,
        n_clusters: int | None = None,
    ) -> WeakSpotResult:
        raw = await self.score_repo.get_low_scores_with_conversations(
            org_id, agent_id, days, threshold
        )

        if not raw:
            return WeakSpotResult(clusters=[], total_weak_scores=0, threshold=threshold)

        total = len(raw)
        previews = [_messages_to_preview(r.messages) for r in raw]

        if total < _MIN_TO_CLUSTER:
            small_clusters = [WeakSpotCluster(
                cluster_id=0,
                size=total,
                avg_score=round(sum(r.avg_score for r in raw) / total, 2),
                theme=previews[0][:200],
                items=[
                    WeakSpotItem(
                        score_id=str(r.score_id),
                        saved_conversation_id=str(r.saved_conversation_id),
                        label=r.label,
                        avg_score=round(r.avg_score, 2),
                        preview_text=previews[i],
                    )
                    for i, r in enumerate(raw)
                ],
            )]
            return WeakSpotResult(
                clusters=small_clusters,
                total_weak_scores=total,
                threshold=threshold,
                note="Not enough data to form multiple clusters — run more evaluations.",
            )

        embeddings = await self.embedding_service.embed_documents(previews)
        X = np.array(embeddings, dtype=np.float32)

        k = n_clusters if n_clusters else min(max(2, total // 5), _MAX_CLUSTERS)
        k = min(k, total)

        kmeans = KMeans(n_clusters=k, random_state=42, n_init=10)
        labels: np.ndarray = kmeans.fit_predict(X)

        clusters: list[WeakSpotCluster] = []
        for cid in range(k):
            indices = [i for i, lb in enumerate(labels) if lb == cid]
            if not indices:
                continue

            members = [raw[i] for i in indices]
            member_previews = [previews[i] for i in indices]

            centroid = kmeans.cluster_centers_[cid]
            dists = np.linalg.norm(X[indices] - centroid, axis=1)
            rep_pos = int(np.argmin(dists))

            avg = sum(m.avg_score for m in members) / len(members)

            # Representative item first, then the 2 lowest-scored others
            others = [(members[i], member_previews[i]) for i in range(len(members)) if i != rep_pos]
            others.sort(key=lambda t: t[0].avg_score)
            top = [(members[rep_pos], member_previews[rep_pos])] + others[:2]

            clusters.append(WeakSpotCluster(
                cluster_id=cid,
                size=len(members),
                avg_score=round(avg, 2),
                theme=member_previews[rep_pos][:200],
                items=[
                    WeakSpotItem(
                        score_id=str(m.score_id),
                        saved_conversation_id=str(m.saved_conversation_id),
                        label=m.label,
                        avg_score=round(m.avg_score, 2),
                        preview_text=pv,
                    )
                    for m, pv in top
                ],
            ))

        clusters.sort(key=lambda c: c.size, reverse=True)
        return WeakSpotResult(clusters=clusters, total_weak_scores=total, threshold=threshold)
