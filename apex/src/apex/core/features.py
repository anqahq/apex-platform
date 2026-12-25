"""Feature switches: which optional product areas are enabled (APEX_FEATURES)."""

from __future__ import annotations

import logging
from collections.abc import Iterable

logger = logging.getLogger(__name__)

KNOWN_FEATURES: frozenset[str] = frozenset(
    {"schedules", "webhooks", "sso", "custom_roles", "agent_versioning", "retention"}
)
DEFAULT_FEATURES = "retention"


def parse_features(raw: str) -> frozenset[str]:
    """Parse a comma-separated feature list; unknown names are logged and ignored."""
    names = {n.strip().lower() for n in raw.split(",") if n.strip()}
    unknown = sorted(names - KNOWN_FEATURES)
    if unknown:
        logger.warning("Ignoring unknown APEX_FEATURES entries: %s", ", ".join(unknown))
    return frozenset(names & KNOWN_FEATURES)


def is_enabled(features: Iterable[str], name: str) -> bool:
    return name in features
