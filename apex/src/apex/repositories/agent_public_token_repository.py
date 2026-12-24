"""Repository for AgentPublicToken CRUD operations."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apex.core.config import settings
from apex.core.security import generate_public_token
from apex.models.agent_public_token import AgentPublicToken
from apex.repositories.base import BaseRepository


class AgentPublicTokenRepository(BaseRepository[AgentPublicToken]):

    def __init__(self, session: AsyncSession):
        super().__init__(AgentPublicToken, session)

    async def create_token(
        self,
        agent_id: UUID,
        organization_id: UUID,
        name: str,
        allowed_origins: list[str] | None = None,
        rate_limit_per_min: int | None = None,
        monthly_token_cap: int | None = None,
    ) -> tuple[AgentPublicToken, str]:
        """Create a new token. Returns (row, plaintext). Plaintext is shown once."""
        plaintext, prefix, bcrypt_hash, fast_hash = generate_public_token(settings.secret_key)
        row = await self.create(
            agent_id=agent_id,
            organization_id=organization_id,
            name=name,
            token_prefix=prefix,
            token_hash=bcrypt_hash,
            token_fast_hash=fast_hash,
            allowed_origins=allowed_origins or [],
            rate_limit_per_min=rate_limit_per_min,
            monthly_token_cap=monthly_token_cap,
            enabled=True,
        )
        return row, plaintext

    async def get_by_fast_hash(self, fast_hash: str) -> AgentPublicToken | None:
        """Look up a token by its HMAC-SHA256 fast hash (hot-path, indexed)."""
        result = await self.session.execute(
            select(AgentPublicToken).where(AgentPublicToken.token_fast_hash == fast_hash)
        )
        return result.scalar_one_or_none()

    async def list_by_agent(self, agent_id: UUID) -> list[AgentPublicToken]:
        result = await self.session.execute(
            select(AgentPublicToken)
            .where(AgentPublicToken.agent_id == agent_id)
            .order_by(AgentPublicToken.created_at.desc())
        )
        return list(result.scalars().all())

    async def revoke(self, token_id: UUID) -> AgentPublicToken | None:
        row = await self.get(token_id)
        if row:
            row.revoked_at = datetime.now(timezone.utc)
            row.enabled = False
            await self.session.flush()
            await self.session.refresh(row)
        return row

    async def touch_last_used(self, token_id: UUID) -> None:
        """Fire-and-forget: update last_used_at. Failures are silently ignored."""
        try:
            row = await self.get(token_id)
            if row:
                row.last_used_at = datetime.now(timezone.utc)
                await self.session.flush()
        except Exception:
            pass
