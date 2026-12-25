"""Warn when the configured embedding model differs from the one that produced the stored vectors."""

import logging
from collections.abc import Callable

from sqlalchemy.ext.asyncio import AsyncSession

from apex.repositories.embedding_meta_repository import EmbeddingMetaRepository

logger = logging.getLogger(__name__)


def embedding_model_mismatch_message(stored: str | None, configured: str) -> str | None:
    """Warning text when the stored vectors came from another model, else None."""
    if stored is None or stored == configured:
        return None
    return (
        f"Embedding model changed: stored vectors were built with '{stored}' but "
        f"EMBEDDING_MODEL is '{configured}'. Search results are meaningless until you re-embed: "
        "run `python -m apex.cli.reembed --all`."
    )


async def warn_on_embedding_model_mismatch(
    session_factory: Callable[[], AsyncSession], configured: str
) -> None:
    """Log (never raise) a warning at startup; the database may not be migrated yet."""
    try:
        async with session_factory() as session:
            stored = await EmbeddingMetaRepository(session).get_model()
    except Exception as exc:  # noqa: BLE001 - a startup check must not block startup
        logger.info("Embedding model check skipped: %s", exc)
        return
    message = embedding_model_mismatch_message(stored, configured)
    if message:
        logger.warning(message)
