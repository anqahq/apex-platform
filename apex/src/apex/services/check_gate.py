"""The pass/fail gate of a check: pure, no I/O."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from apex.services.evaluation_catalog_service import CompareRow, overall_scores, row_delta

DEFAULT_MAX_DROP = 0.3
_EPSILON = 1e-9


@dataclass(frozen=True)
class GateThresholds:
    """``max_drop``: largest allowed fall of the overall score (and of any single item when
    counting regressions). ``min_score`` and ``max_regressed_items`` are optional extra limits."""

    max_drop: float = DEFAULT_MAX_DROP
    min_score: float | None = None
    max_regressed_items: int | None = None


@dataclass(frozen=True)
class GateResult:
    passed: bool
    baseline_overall: float | None
    new_overall: float | None
    delta: float | None
    regressed: tuple[UUID, ...]
    errored_items: tuple[UUID, ...]
    reasons: tuple[str, ...]


def is_regressed(row: CompareRow, max_drop: float) -> bool:
    """An item got worse by more than ``max_drop``, or had a baseline score and lost its new one."""
    if row.baseline is None:
        return False
    delta = row_delta(row)
    return delta is None or delta < -max_drop - _EPSILON


def is_errored(row: CompareRow) -> bool:
    """An item without a score on either side: it failed to run or be judged, so it cannot be compared."""
    return row.baseline is None or row.new is None


def evaluate_gate(rows: Sequence[CompareRow], thresholds: GateThresholds) -> GateResult:
    """Pass unless the overall score dropped too far, fell under ``min_score``, too many items
    regressed, or any item has no score on either side (``errored_items``: a lost target score
    or a baseline that cannot be compared). Such items are left out of the averages; with no
    comparable item the gate fails, because nothing was verified."""
    baseline, new, delta = overall_scores(list(rows))
    regressed = tuple(r.saved_conversation_id for r in rows if is_regressed(r, thresholds.max_drop))
    errored = tuple(r.saved_conversation_id for r in rows if is_errored(r))
    reasons: list[str] = []
    if errored:
        reasons.append(f"{len(errored)} items have no score on one side and cannot be compared")
    if delta is None:
        reasons.append("No item has both a baseline and a new score")
    elif delta < -thresholds.max_drop - _EPSILON:
        reasons.append(f"Overall score dropped by {-delta:.2f} (allowed {thresholds.max_drop:g})")
    if new is not None and thresholds.min_score is not None and new < thresholds.min_score:
        reasons.append(f"Overall score {new:.2f} is below the minimum {thresholds.min_score:g}")
    limit = thresholds.max_regressed_items
    if limit is not None and len(regressed) > limit:
        reasons.append(f"{len(regressed)} items regressed (allowed {limit})")
    return GateResult(not reasons, baseline, new, delta, regressed, errored, tuple(reasons))
