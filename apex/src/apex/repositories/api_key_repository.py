"""Repository for ApiKey CRUD operations."""

from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apex.core.config import settings
from apex.core.security import generate_api_key
from apex.models.api_key import ApiKey
from apex.repositories.base import BaseRepository


class ApiKeyRepository(BaseRepository[ApiKey]):

    def __init__(self, session: AsyncSession):
        super().__init__(ApiKey, session)

    async def create_key(
        self,
        org_id: UUID,
        user_id: Optional[UUID],
        name: str,
        scopes: list[str],
        expires_at: Optional[datetime] = None,
    ) -> tuple[ApiKey, str]:
        """Create a new API key. Returns (row, plaintext). Plaintext shown once."""
        plaintext, prefix, bcrypt_hash, fast_hash = generate_api_key(settings.secret_key)
        row = await self.create(
            organization_id=org_id,
            user_id=user_id,
            name=name,
            key_prefix=prefix,
            key_hash=bcrypt_hash,
            key_fast_hash=fast_hash,
            scopes=scopes,
            expires_at=expires_at,
        )
        return row, plaintext

    async def get_by_fast_hash(self, fast_hash: str) -> Optional[ApiKey]:
        """Look up a key by its HMAC-SHA256 fast hash (hot-path, indexed)."""
        result = await self.session.execute(
            select(ApiKey).where(ApiKey.key_fast_hash == fast_hash)
        )
        return result.scalar_one_or_none()

    async def list_by_org(self, org_id: UUID) -> list[ApiKey]:
        result = await self.session.execute(
            select(ApiKey)
            .where(ApiKey.organization_id == org_id)
            .order_by(ApiKey.created_at.desc())
        )
        return list(result.scalars().all())

    async def revoke(self, key_id: UUID) -> Optional[ApiKey]:
        row = await self.get(key_id)
        if row:
            row.revoked_at = datetime.now(timezone.utc)
            await self.session.flush()
            await self.session.refresh(row)
        return row

    async def touch_last_used(self, key_id: UUID) -> None:
        """Fire-and-forget: update last_used_at. Failures are silently ignored."""
        try:
            row = await self.get(key_id)
            if row:
                row.last_used_at = datetime.now(timezone.utc)
                await self.session.flush()
        except Exception:
            pass
