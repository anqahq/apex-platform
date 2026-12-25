"""Connection management service."""

import logging
from datetime import datetime, timezone
from typing import Any, Callable, Optional
from uuid import UUID

import httpx
from sqlalchemy.exc import IntegrityError

from apex.core.config import settings
from apex.core.exceptions import BadGatewayError, ConflictError, NotFoundError, ValidationError
from apex.core.secret_box import encrypt, is_configured
from apex.models.connection import Connection
from apex.repositories.connection_repository import ConnectionRepository
from apex.runtime.providers import ensure_provider_allowed, is_keyless_provider, resolve_api_key
from apex.services.connection_keys import STORED, resolve_connection_key
from apex.services.connection_probe import (
    ModelInfo,
    ModelListCache,
    ProbeError,
    ProbeTarget,
    TestResult,
    check_target,
    fetch_models,
)

logger = logging.getLogger(__name__)

NO_ENCRYPTION_KEY_MESSAGE = "Set APEX_ENCRYPTION_KEY on the server to store API keys"
_KEY_FIELDS = (
    "api_key_encrypted", "api_key_last4", "key_updated_at", "key_updated_by", "key_status",
)


def ensure_connection_provider_allowed(provider: Optional[str], connection_type: Optional[str]) -> None:
    """Raise ValidationError if provider or connection_type is a disallowed (test-only) provider."""
    for value in (provider, connection_type):
        if value:
            try:
                ensure_provider_allowed(value)
            except ValueError as e:
                raise ValidationError(str(e)) from e


def key_fields(
    api_key: str, *, actor_id: Optional[UUID], now: datetime, encryption_key: str
) -> dict[str, Any]:
    """Column values for a freshly stored key (ciphertext, last4, audit stamps)."""
    if not is_configured(encryption_key):
        raise ValidationError(NO_ENCRYPTION_KEY_MESSAGE)
    return {
        "api_key_encrypted": encrypt(api_key, encryption_key),
        "api_key_last4": api_key[-4:],
        "key_updated_at": now,
        "key_updated_by": actor_id,
        "key_status": "unknown",
    }


CLEARED_KEY_FIELDS: dict[str, Any] = {
    "api_key_encrypted": None, "api_key_last4": None, "key_updated_at": None,
    "key_updated_by": None, "key_status": "unknown",
}


class ConnectionService:
    def __init__(
        self,
        repo: ConnectionRepository,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] = httpx.AsyncClient,
        model_cache: ModelListCache | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        encryption_key: Callable[[], str] = lambda: settings.apex_encryption_key,
    ):
        self.repo = repo
        self._http_client_factory = http_client_factory
        self._model_cache = model_cache or ModelListCache()
        self._clock = clock
        self._encryption_key = encryption_key

    async def create_connection(
        self,
        *,
        organization_id: UUID,
        name: str,
        connection_type: str,
        provider: str,
        base_url: Optional[str] = None,
        auth_type: str,
        api_key_env_var: Optional[str] = None,
        api_key: Optional[str] = None,
        actor_id: Optional[UUID] = None,
        config: Optional[dict] = None,
    ) -> Connection:
        ensure_connection_provider_allowed(provider, connection_type)
        stored: dict[str, Any] = {}
        if auth_type == STORED or api_key:
            if not api_key:
                raise ValidationError("api_key is required when auth_type is 'stored'")
            auth_type = STORED
            stored = key_fields(
                api_key, actor_id=actor_id, now=self._clock(), encryption_key=self._encryption_key()
            )
        conn = await self.repo.create(
            organization_id=organization_id,
            name=name,
            connection_type=connection_type,
            provider=provider,
            base_url=base_url,
            auth_type=auth_type,
            api_key_env_var=api_key_env_var,
            config=config or {},
            **stored,
        )
        logger.info(f"Created connection {conn.id} ({conn.name})")
        return conn

    async def get_connection(self, connection_id: UUID, organization_id: UUID) -> Optional[Connection]:
        return await self.repo.get_for_org(connection_id, organization_id)

    async def list_connections(self, organization_id: UUID, skip: int = 0, limit: int = 100) -> list[Connection]:
        return await self.repo.get_by_organization(organization_id, skip=skip, limit=limit)

    async def update_connection(
        self,
        connection_id: UUID,
        organization_id: UUID,
        *,
        api_key: Optional[str] = None,
        actor_id: Optional[UUID] = None,
        **kwargs,
    ) -> Optional[Connection]:
        ensure_connection_provider_allowed(kwargs.get("provider"), kwargs.get("connection_type"))
        existing = await self.repo.get_for_org(connection_id, organization_id)
        if not existing:
            return None

        # Merge config if provided
        if "config" in kwargs and kwargs["config"] is not None:
            kwargs["config"] = {**(existing.config or {}), **kwargs["config"]}

        values: dict[str, Any] = {k: v for k, v in kwargs.items() if v is not None}
        new_auth = values.get("auth_type", existing.auth_type)
        if api_key:
            values["auth_type"] = STORED
            values.update(
                key_fields(
                    api_key, actor_id=actor_id, now=self._clock(), encryption_key=self._encryption_key()
                )
            )
        elif new_auth == STORED and not existing.api_key_encrypted:
            raise ValidationError("api_key is required when auth_type is 'stored'")
        elif new_auth != STORED and existing.auth_type == STORED:
            values.update(CLEARED_KEY_FIELDS)
        if values.get("base_url", existing.base_url) != existing.base_url or api_key:
            self._model_cache.invalidate(str(connection_id))

        updated = await self.repo.update(connection_id, **values)
        if updated:
            logger.info(f"Updated connection {connection_id}")
        return updated

    async def delete_connection(
        self, connection_id: UUID, organization_id: UUID, *, force: bool = False
    ) -> bool:
        existing = await self.repo.get_for_org(connection_id, organization_id)
        if not existing:
            return False
        agents = await self.repo.agent_names_using(connection_id)
        if agents and not force:
            raise ConflictError(
                f"Connection is used by agents: {', '.join(agents)}. "
                "Reassign them, or delete with ?force=true."
            )
        try:
            deleted = await self.repo.delete(connection_id)
        except IntegrityError as e:
            raise ConflictError(
                "Connection is still referenced by agents; reassign them first."
            ) from e
        self._model_cache.invalidate(str(connection_id))
        return deleted

    def _target_for_saved(self, conn: Connection) -> ProbeTarget:
        try:
            api_key = resolve_connection_key(conn, self._encryption_key())
        except ValueError as e:
            raise ProbeError(str(e)) from None
        return _target(conn.provider, conn.connection_type, conn.base_url, api_key, conn.config)

    async def test_saved(self, connection_id: UUID, organization_id: UUID) -> TestResult:
        conn = await self.repo.get_for_org(connection_id, organization_id)
        if not conn:
            raise NotFoundError("Connection not found")
        try:
            target = self._target_for_saved(conn)
        except ProbeError as e:
            return TestResult(ok=False, error=str(e))
        async with self._http_client_factory() as client:
            result = await check_target(target, client)
        await self._record_probe(conn, result)
        return result

    async def _record_probe(self, conn: Connection, result: TestResult) -> None:
        if conn.auth_type != STORED:
            return
        status = "ok" if result.ok else (
            "rejected" if result.error and "rejected the API key" in result.error else None
        )
        if status and status != conn.key_status:
            await self.repo.update(conn.id, key_status=status)

    async def test_unsaved(
        self,
        *,
        provider: str,
        connection_type: Optional[str],
        base_url: Optional[str],
        api_key: Optional[str],
        api_key_env_var: Optional[str],
        api_version: Optional[str],
    ) -> TestResult:
        ensure_connection_provider_allowed(provider, connection_type)
        try:
            key = api_key or _env_key(provider, connection_type, api_key_env_var)
        except ValueError as e:
            return TestResult(ok=False, error=str(e))
        target = _target(provider, connection_type, base_url, key, {"api_version": api_version})
        async with self._http_client_factory() as client:
            return await check_target(target, client)

    async def list_models(self, connection_id: UUID, organization_id: UUID) -> list[ModelInfo]:
        conn = await self.repo.get_for_org(connection_id, organization_id)
        if not conn:
            raise NotFoundError("Connection not found")
        cache_key = str(connection_id)
        cached = self._model_cache.get(cache_key)
        if cached is not None:
            return cached
        try:
            target = self._target_for_saved(conn)
            async with self._http_client_factory() as client:
                models = await fetch_models(target, client)
        except ProbeError as e:
            raise BadGatewayError(str(e)) from None
        self._model_cache.put(cache_key, models)
        return models


def _effective_provider(provider: str, connection_type: Optional[str]) -> str:
    conn_type = (connection_type or "").lower()
    return conn_type if is_keyless_provider(conn_type) else provider.lower()


def _target(
    provider: str,
    connection_type: Optional[str],
    base_url: Optional[str],
    api_key: Optional[str],
    config: Optional[dict],
) -> ProbeTarget:
    return ProbeTarget(
        provider=_effective_provider(provider, connection_type),
        base_url=base_url,
        api_key=api_key,
        api_version=(config or {}).get("api_version"),
    )


def _env_key(provider: str, connection_type: Optional[str], env_var: Optional[str]) -> Optional[str]:
    return resolve_api_key(
        provider.lower(), connection_type=connection_type, api_key_env_var=env_var
    )
