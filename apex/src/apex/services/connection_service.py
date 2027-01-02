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
from apex.models.model_ref import ModelRef
from apex.repositories.connection_repository import ConnectionRepository
from apex.repositories.model_ref_repository import ModelRefRepository
from apex.core.url_guard import Resolver, UrlBlockedError, system_resolver
from apex.runtime.providers import (
    ensure_provider_allowed,
    env_key_name,
    parse_env_var_list,
    resolve_api_key,
)
from apex.services.connection_keys import (
    STORED,
    effective_provider,
    guard_model_url,
    resolve_connection_key,
)
from apex.services.connection_probe import (
    ModelInfo,
    ModelListCache,
    ProbeError,
    ProbeStatus,
    ProbeTarget,
    TestResult,
    check_target,
    fetch_models,
    model_cache_key,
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
        model_refs: ModelRefRepository | None = None,
        http_client_factory: Callable[[], httpx.AsyncClient] = httpx.AsyncClient,
        model_cache: ModelListCache | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        encryption_key: Callable[[], str] = lambda: settings.apex_encryption_key,
        shared_key_env_vars: Callable[[], frozenset[str]] = lambda: parse_env_var_list(
            settings.apex_shared_key_env_vars
        ),
        allow_private_urls: Callable[[], bool] = lambda: settings.apex_allow_private_model_urls,
        resolver: Resolver = system_resolver,
    ):
        self.repo = repo
        self._model_refs = model_refs
        self._http_client_factory = http_client_factory
        self._model_cache = model_cache or ModelListCache()
        self._clock = clock
        self._encryption_key = encryption_key
        self._shared_key_env_vars = shared_key_env_vars
        self._allow_private_urls = allow_private_urls
        self._resolver = resolver

    def _guard_url(self, provider: str, connection_type: Optional[str], base_url: Optional[str]) -> None:
        guard_model_url(
            provider,
            connection_type,
            base_url,
            allow_private_flag=self._allow_private_urls(),
            resolver=self._resolver,
        )

    def _validated(
        self,
        provider: str,
        connection_type: Optional[str],
        base_url: Optional[str],
        auth_type: str,
        api_key_env_var: Optional[str],
    ) -> None:
        """Save/test-time policy: URL guard, and env-var keys only per allowlist + default URL."""
        try:
            self._guard_url(provider, connection_type, base_url)
            if auth_type not in (STORED, "none"):
                env_key_name(
                    provider, connection_type, api_key_env_var, base_url, self._shared_key_env_vars()
                )
        except ValueError as e:
            raise ValidationError(str(e)) from e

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
            api_key_env_var = None
            stored = key_fields(
                api_key, actor_id=actor_id, now=self._clock(), encryption_key=self._encryption_key()
            )
        self._validated(provider, connection_type, base_url, auth_type, api_key_env_var)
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

    async def create_connection_with_model(
        self, *, default_model: Optional[str] = None, **fields: Any
    ) -> tuple[Connection, Optional[ModelRef]]:
        """Create a connection and, when ``default_model`` is given, its ModelRef (one transaction)."""
        conn = await self.create_connection(**fields)
        default_model = (default_model or "").strip()
        if not default_model or self._model_refs is None:
            return conn, None
        model_ref = await self._model_refs.create(
            organization_id=conn.organization_id,
            name=default_model,
            runtime_id=default_model,
            connection_id=conn.id,
            config={},
        )
        return conn, model_ref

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
        if (
            not api_key
            and new_auth == STORED
            and existing.auth_type == STORED
            and (
                values.get("base_url", existing.base_url) != existing.base_url
                or values.get("provider", existing.provider) != existing.provider
            )
        ):
            raise ValidationError(
                "Changing the base URL or provider of a connection with a stored key "
                "requires a new api_key in the same request"
            )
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
        env_fields = ("provider", "connection_type", "base_url", "auth_type", "api_key_env_var")
        # An untouched env policy (e.g. a rename) must not break rows created before the allowlist
        env_changed = any(k in values and values[k] != getattr(existing, k) for k in env_fields)
        self._validated(
            values.get("provider", existing.provider),
            values.get("connection_type", existing.connection_type),
            values.get("base_url", existing.base_url),
            values.get("auth_type", existing.auth_type) if env_changed else STORED,
            values.get("api_key_env_var", existing.api_key_env_var),
        )

        updated = await self.repo.update(connection_id, **values)
        if updated:
            logger.info(f"Updated connection {connection_id}")
        return updated

    async def delete_connection(self, connection_id: UUID, organization_id: UUID) -> bool:
        existing = await self.repo.get_for_org(connection_id, organization_id)
        if not existing:
            return False
        agents = await self.repo.agent_names_using(connection_id)
        if agents:
            raise ConflictError(
                f"Connection is used by agents: {', '.join(agents)}. Reassign them first."
            )
        try:
            return await self.repo.delete(connection_id)
        except IntegrityError as e:
            raise ConflictError(
                "Connection is still referenced by agents; reassign them first."
            ) from e

    def _target_for_saved(self, conn: Connection) -> ProbeTarget:
        try:
            api_key = resolve_connection_key(conn, self._encryption_key())
        except ValueError as e:
            raise ProbeError(str(e)) from None
        try:
            self._guard_url(conn.provider, conn.connection_type, conn.base_url)
        except UrlBlockedError as e:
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
        status = {ProbeStatus.OK: "ok", ProbeStatus.KEY_REJECTED: "rejected"}.get(result.status)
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
        self._validated(
            provider, connection_type, base_url, STORED if api_key else "env", api_key_env_var
        )
        try:
            key = api_key or resolve_api_key(
                provider.lower(),
                connection_type=connection_type,
                api_key_env_var=api_key_env_var,
                base_url=base_url,
                allowlist=self._shared_key_env_vars(),
            )
        except ValueError as e:
            return TestResult(ok=False, error=str(e), status=ProbeStatus.ERROR)
        target = _target(provider, connection_type, base_url, key, {"api_version": api_version})
        async with self._http_client_factory() as client:
            return await check_target(target, client)

    async def list_models(self, connection_id: UUID, organization_id: UUID) -> list[ModelInfo]:
        conn = await self.repo.get_for_org(connection_id, organization_id)
        if not conn:
            raise NotFoundError("Connection not found")
        cache_key = model_cache_key(conn)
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


def _target(
    provider: str,
    connection_type: Optional[str],
    base_url: Optional[str],
    api_key: Optional[str],
    config: Optional[dict],
) -> ProbeTarget:
    return ProbeTarget(
        provider=effective_provider(provider, connection_type),
        base_url=base_url,
        api_key=api_key,
        api_version=(config or {}).get("api_version"),
    )
