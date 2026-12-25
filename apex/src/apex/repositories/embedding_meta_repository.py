"""Data access for ``embedding_meta`` (embedding model the stored vectors belong to)."""

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from apex.models.embedding_meta import EMBEDDING_MODEL_KEY, EmbeddingMeta


class EmbeddingMetaRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_model(self) -> str | None:
        result = await self.session.execute(
            select(EmbeddingMeta.value).where(EmbeddingMeta.key == EMBEDDING_MODEL_KEY)
        )
        return result.scalar_one_or_none()

    async def record_model_if_absent(self, model: str) -> None:
        await self.session.execute(
            insert(EmbeddingMeta)
            .values(key=EMBEDDING_MODEL_KEY, value=model)
            .on_conflict_do_nothing(index_elements=["key"])
        )

    async def set_model(self, model: str) -> None:
        stmt = insert(EmbeddingMeta).values(key=EMBEDDING_MODEL_KEY, value=model)
        await self.session.execute(
            stmt.on_conflict_do_update(
                index_elements=["key"], set_={"value": stmt.excluded.value, "updated_at": func.now()}
            )
        )
