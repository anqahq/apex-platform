"""Connection management service."""

import logging
from typing import Optional
from uuid import UUID

from apex.core.exceptions import ValidationError
from apex.models.connection import Connection
from apex.repositories.connection_repository import ConnectionRepository
from apex.runtime.providers import ensure_provider_allowed

logger = logging.getLogger(__name__)


def ensure_connection_provider_allowed(provider: Optional[str], connection_type: Optional[str]) -> None:
    """Raise ValidationError if provider or connection_type is a disallowed (test-only) provider."""
    for value in (provider, connection_type):
        if value:
            try:
                ensure_provider_allowed(value)
            except ValueError as e:
                raise ValidationError(str(e)) from e


class ConnectionService:
    def __init__(self, repo: ConnectionRepository):
        self.repo = repo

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
        config: Optional[dict] = None,
    ) -> Connection:
        ensure_connection_provider_allowed(provider, connection_type)
        conn = await self.repo.create(
            organization_id=organization_id,
            name=name,
            connection_type=connection_type,
            provider=provider,
            base_url=base_url,
            auth_type=auth_type,
            api_key_env_var=api_key_env_var,
            config=config or {},
        )
        logger.info(f"Created connection {conn.id} ({conn.name})")
        return conn

    async def get_connection(self, connection_id: UUID, organization_id: UUID) -> Optional[Connection]:
        return await self.repo.get_for_org(connection_id, organization_id)

    async def list_connections(self, organization_id: UUID, skip: int = 0, limit: int = 100) -> list[Connection]:
        return await self.repo.get_by_organization(organization_id, skip=skip, limit=limit)

    async def update_connection(
        self, connection_id: UUID, organization_id: UUID, **kwargs
    ) -> Optional[Connection]:
        ensure_connection_provider_allowed(kwargs.get("provider"), kwargs.get("connection_type"))
        existing = await self.repo.get_for_org(connection_id, organization_id)
        if not existing:
            return None

        # Merge config if provided
        if "config" in kwargs and kwargs["config"] is not None:
            kwargs["config"] = {**(existing.config or {}), **kwargs["config"]}

        updated = await self.repo.update(connection_id, **{k: v for k, v in kwargs.items() if v is not None})
        if updated:
            logger.info(f"Updated connection {connection_id}")
        return updated

    async def delete_connection(self, connection_id: UUID, organization_id: UUID) -> bool:
        existing = await self.repo.get_for_org(connection_id, organization_id)
        if not existing:
            return False
        return await self.repo.delete(connection_id)

