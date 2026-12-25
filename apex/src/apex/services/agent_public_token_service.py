"""Control-plane management of per-agent public tokens."""

from uuid import UUID

from apex.core.exceptions import NotFoundError
from apex.models.agent_public_token import AgentPublicToken
from apex.repositories.agent_public_token_repository import AgentPublicTokenRepository
from apex.repositories.agent_repository import AgentRepository


class AgentPublicTokenService:
    def __init__(self, agent_repo: AgentRepository, token_repo: AgentPublicTokenRepository):
        self.agent_repo = agent_repo
        self.token_repo = token_repo

    async def _require_agent(self, agent_id: UUID, organization_id: UUID) -> None:
        agent = await self.agent_repo.get(agent_id)
        if not agent or agent.organization_id != organization_id:
            raise NotFoundError("Agent not found")

    async def create(
        self,
        agent_id: UUID,
        organization_id: UUID,
        name: str,
        allowed_origins: list[str] | None,
        rate_limit_per_min: int | None,
    ) -> tuple[AgentPublicToken, str]:
        """Returns (row, plaintext); the plaintext exists only in this return value."""
        await self._require_agent(agent_id, organization_id)
        return await self.token_repo.create_token(
            agent_id=agent_id,
            organization_id=organization_id,
            name=name,
            allowed_origins=allowed_origins,
            rate_limit_per_min=rate_limit_per_min,
        )

    async def list(self, agent_id: UUID, organization_id: UUID) -> list[AgentPublicToken]:
        await self._require_agent(agent_id, organization_id)
        return await self.token_repo.list_by_agent(agent_id)

    async def revoke(self, agent_id: UUID, token_id: UUID, organization_id: UUID) -> None:
        token = await self.token_repo.get(token_id)
        if not token or token.agent_id != agent_id or token.organization_id != organization_id:
            raise NotFoundError("Token not found")
        await self.token_repo.revoke(token_id)
