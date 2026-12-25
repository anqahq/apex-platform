"""Connection API-key resolution and key health tracking."""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from apex.core.config import settings
from apex.core.exceptions import ProviderAuthError
from apex.core.secret_box import SecretBoxError, decrypt
from apex.repositories.connection_repository import ConnectionRepository
from apex.runtime.errors import ProviderError
from apex.runtime.providers import resolve_api_key

logger = logging.getLogger(__name__)

STORED = "stored"
LAST_USED_MIN_INTERVAL = timedelta(minutes=1)
AUTH_FAILURE_CODES = frozenset({401, 403})


def resolve_connection_key(conn: Any, encryption_key: str | None = None) -> str | None:
    """The connection's API key: ``stored`` -> decrypt, ``env`` -> environment, ``none`` -> None.

    Raises:
        ValueError: no usable key (message is safe to show to the caller).
    """
    if (conn.auth_type or "").lower() == STORED:
        if not conn.api_key_encrypted:
            raise ValueError(f"Connection '{conn.name}' has no stored API key")
        try:
            return decrypt(
                conn.api_key_encrypted,
                settings.apex_encryption_key if encryption_key is None else encryption_key,
            )
        except SecretBoxError as e:
            raise ValueError(f"Stored API key for connection '{conn.name}' cannot be decrypted") from e
    return resolve_api_key(
        (conn.provider or "").lower(),
        connection_type=(conn.connection_type or "").lower(),
        api_key_env_var=conn.api_key_env_var,
        auth_type=conn.auth_type,
        label=conn.name,
    )


def is_auth_failure(error: BaseException) -> bool:
    return isinstance(error, ProviderError) and error.status_code in AUTH_FAILURE_CODES


def should_touch_last_used(conn: Any, now: datetime) -> bool:
    """Throttle: write ``last_used_at`` / heal ``key_status`` at most once per interval."""
    if conn.key_status == "rejected":
        return True
    last = conn.last_used_at
    return last is None or now - last >= LAST_USED_MIN_INTERVAL


class ConnectionKeyHealth:
    """Records key outcomes in their own short transaction (the caller's may roll back)."""

    def __init__(
        self,
        session_factory: Callable[[], AsyncSession],
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._session_factory = session_factory
        self._clock = clock

    async def _update(self, connection_id: UUID, **values: Any) -> None:
        try:
            async with self._session_factory() as session:
                await ConnectionRepository(session).update(connection_id, **values)
                await session.commit()
        except Exception:
            logger.warning("Could not record key status for connection %s", connection_id)

    async def mark_rejected(self, conn: Any) -> ProviderAuthError:
        """Set ``key_status=rejected`` and return the domain error to raise."""
        await self._update(conn.id, key_status="rejected")
        return ProviderAuthError(conn.name)

    async def mark_used(self, conn: Any) -> None:
        now = self._clock()
        if should_touch_last_used(conn, now):
            await self._update(conn.id, last_used_at=now, key_status="ok")
