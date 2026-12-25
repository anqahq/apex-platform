"""Repository for durable conversation state. The caller owns the transaction."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from apex.models.agent import Agent
from apex.models.conversation_state import ConversationStateRecord
from apex.repositories.base import BaseRepository


class ConversationStateRepository(BaseRepository[ConversationStateRecord]):
    def __init__(self, session: AsyncSession):
        super().__init__(ConversationStateRecord, session)

    async def get_fresh(
        self, principal: str, conversation_id: UUID, not_before: datetime
    ) -> ConversationStateRecord | None:
        result = await self.session.execute(
            select(ConversationStateRecord).where(
                ConversationStateRecord.principal == principal,
                ConversationStateRecord.conversation_id == conversation_id,
                ConversationStateRecord.last_activity_at >= not_before,
            )
        )
        return result.scalar_one_or_none()

    async def upsert(
        self,
        *,
        principal: str,
        conversation_id: UUID,
        agent_id: UUID,
        messages: list,
        message_count: int,
        created_at: datetime,
        last_activity_at: datetime,
    ) -> None:
        stmt = pg_insert(ConversationStateRecord).values(
            principal=principal,
            conversation_id=conversation_id,
            agent_id=agent_id,
            messages=messages,
            message_count=message_count,
            created_at=created_at,
            last_activity_at=last_activity_at,
        )
        await self.session.execute(
            stmt.on_conflict_do_update(
                constraint="uq_conversation_states_principal_conversation",
                set_={
                    "agent_id": stmt.excluded.agent_id,
                    "messages": stmt.excluded.messages,
                    "message_count": stmt.excluded.message_count,
                    "last_activity_at": stmt.excluded.last_activity_at,
                    "updated_at": stmt.excluded.last_activity_at,
                },
            )
        )

    async def delete_one(self, principal: str, conversation_id: UUID) -> int:
        result = await self.session.execute(
            delete(ConversationStateRecord).where(
                ConversationStateRecord.principal == principal,
                ConversationStateRecord.conversation_id == conversation_id,
            )
        )
        return result.rowcount  # type: ignore[attr-defined,no-any-return]

    async def delete_for_principal(self, principal: str) -> int:
        result = await self.session.execute(
            delete(ConversationStateRecord).where(ConversationStateRecord.principal == principal)
        )
        return result.rowcount  # type: ignore[attr-defined,no-any-return]

    async def delete_inactive_before(self, cutoff: datetime) -> int:
        result = await self.session.execute(
            delete(ConversationStateRecord).where(ConversationStateRecord.last_activity_at < cutoff)
        )
        return result.rowcount  # type: ignore[attr-defined,no-any-return]

    async def delete_inactive_before_for_org(self, org_id: UUID, cutoff: datetime) -> int:
        org_agents = select(Agent.id).where(Agent.organization_id == org_id)
        result = await self.session.execute(
            delete(ConversationStateRecord).where(
                ConversationStateRecord.agent_id.in_(org_agents),
                ConversationStateRecord.last_activity_at < cutoff,
            )
        )
        return result.rowcount  # type: ignore[attr-defined,no-any-return]
