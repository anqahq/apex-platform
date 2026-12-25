"""Feature switches: which optional product areas are enabled (APEX_FEATURES)."""

from __future__ import annotations

import logging
from functools import lru_cache

logger = logging.getLogger(__name__)

KNOWN_FEATURES: frozenset[str] = frozenset(
    {"schedules", "webhooks", "sso", "custom_roles", "agent_versioning", "retention"}
)
DEFAULT_FEATURES = "retention"


@lru_cache(maxsize=None)
def parse_features(raw: str) -> frozenset[str]:
    """Parse a comma-separated feature list; unknown names are logged and ignored.

    Cached per raw value, so an unknown name warns once, not on every ``settings.features`` read.
    """
    names = {n.strip().lower() for n in raw.split(",") if n.strip()}
    unknown = sorted(names - KNOWN_FEATURES)
    if unknown:
        logger.warning("Ignoring unknown APEX_FEATURES entries: %s", ", ".join(unknown))
    return frozenset(names & KNOWN_FEATURES)

