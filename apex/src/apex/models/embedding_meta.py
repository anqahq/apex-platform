"""Key/value facts about the stored vectors (which embedding model produced them)."""

from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from apex.models.base import Base

EMBEDDING_MODEL_KEY = "embedding_model"


class EmbeddingMeta(Base):
    __tablename__ = "embedding_meta"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(255), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
