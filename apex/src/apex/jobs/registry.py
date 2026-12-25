"""Handler registry and periodic job table."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Mapping, Optional, Sequence

from apex.jobs.context import Handler


def build_handlers(**handlers: Handler) -> dict[str, Handler]:
    """Build the registry from injected handlers (keyword name = job type)."""
    return dict(handlers)


@dataclass(frozen=True)
class PeriodicJob:
    job_type: str
    interval: timedelta


def periodic_due(last_created: Optional[datetime], interval: timedelta, now: datetime) -> bool:
    return last_created is None or now - last_created >= interval


def due_periodic_types(
    table: Sequence[PeriodicJob],
    last_created: Mapping[str, Optional[datetime]],
    now: datetime,
) -> list[str]:
    return [
        p.job_type
        for p in table
        if periodic_due(last_created.get(p.job_type), p.interval, now)
    ]


def validate_periodic(table: Sequence[PeriodicJob], handlers: Mapping[str, Handler]) -> None:
    missing = [p.job_type for p in table if p.job_type not in handlers]
    if missing:
        raise ValueError(f"Periodic jobs without handler: {missing}")
