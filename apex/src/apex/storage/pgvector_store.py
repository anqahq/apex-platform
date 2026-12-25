"""pgvector-backed VectorStore implementation.

Implements the apex.rag.VectorStore protocol so apex can use persistent
vector storage. Swapping to another backend (e.g. Qdrant) only requires
a new class implementing the same interface and a config change.
"""

import json
import logging
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apex.rag import Document, reciprocal_rank_fusion

logger = logging.getLogger(__name__)

# Must match the generated column in migration a7c1e4f2b9d3.
FTS_CONFIG = "english"
FTS_COLUMN = "content_tsv"


def _row_to_document(row) -> Document:
    meta = row["metadata"] or {}
    if not isinstance(meta, dict):
        meta = dict(meta) if meta else {}
    return Document(
        content=row["content"], metadata={str(k): str(v) for k, v in meta.items()}
    )


def _filters_clause(filters: list[dict]) -> tuple[str, dict]:
    """OR of JSONB containment clauses; every dict is one bound JSON parameter."""
    if not filters:
        return "", {}
    params = {f"mf{i}": json.dumps(f) for i, f in enumerate(filters)}
    clauses = [f"metadata @> CAST(:{name} AS jsonb)" for name in params]
    return "(" + " OR ".join(clauses) + ")", params


def _embedding_to_pg(embedding: list[float]) -> str:
    """Format embedding for PostgreSQL vector literal."""
    return "[" + ",".join(str(x) for x in embedding) + "]"


class PgVectorStore:
    """Persistent vector store using PostgreSQL + pgvector.

    Implements apex.rag.VectorStore. Uses the same database
    as apex; table and dimension are configurable for easy migration.
    """

    def __init__(
        self,
        database_url: str,
        *,
        table_name: str = "vector_embeddings",
        embedding_dimension: int = 384,
    ):
        """Initialize pgvector store.

        Args:
            database_url: Async PostgreSQL URL (postgresql+asyncpg://...).
            table_name: Table name for embeddings (default from config).
            embedding_dimension: Vector dimension; must match your embedding model.
        """
        self._engine = create_async_engine(database_url, pool_pre_ping=True)
        self._session_factory = async_sessionmaker(
            self._engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autocommit=False,
            autoflush=False,
        )
        self._table = table_name
        self._dim = embedding_dimension
        logger.info(
            "Initialized PgVectorStore table=%s dimension=%s",
            table_name,
            embedding_dimension,
        )

    async def add_documents(
        self,
        documents: list[Document],
        embeddings: list[list[float]],
        *,
        ids: list[str] | None = None,
    ) -> list[str]:
        if len(documents) != len(embeddings):
            raise ValueError(
                f"Documents ({len(documents)}) and embeddings ({len(embeddings)}) length mismatch"
            )
        if ids is None:
            ids = [str(uuid.uuid4()) for _ in documents]
        elif len(ids) != len(documents):
            raise ValueError(
                f"IDs ({len(ids)}) and documents ({len(documents)}) length mismatch"
            )

        async with self._session_factory() as session:
            for doc_id, doc, embedding in zip(ids, documents, embeddings, strict=True):
                meta = doc.metadata or {}
                emb_str = _embedding_to_pg(embedding)
                await session.execute(
                    text(
                        f"""
                        INSERT INTO {self._table} (id, embedding, content, metadata)
                        VALUES (:id, CAST(:embedding AS vector), :content, CAST(:meta_json AS jsonb))
                        ON CONFLICT (id) DO UPDATE SET
                            embedding = EXCLUDED.embedding,
                            content = EXCLUDED.content,
                            metadata = EXCLUDED.metadata
                        """
                    ),
                    {
                        "id": doc_id,
                        "embedding": emb_str,
                        "content": doc.content,
                        "meta_json": _metadata_to_json(meta),
                    },
                )
            await session.commit()
        return ids

    async def similarity_search(
        self,
        query_embedding: list[float],
        *,
        k: int = 5,
        filter: dict[str, str] | None = None,
    ) -> list[Document]:
        results = await self.similarity_search_with_score(
            query_embedding, k=k, filter=filter
        )
        return [doc for doc, _ in results]

    async def similarity_search_with_score(
        self,
        query_embedding: list[float],
        *,
        k: int = 5,
        filter: dict[str, str] | None = None,
    ) -> list[tuple[Document, float]]:
        q_emb = _embedding_to_pg(query_embedding)
        where_clause = ""
        params: dict = {"q": q_emb, "k": k}
        if filter:
            # Use JSONB containment (@>) so all filter keys are safe — the entire
            # dict is passed as a single JSON parameter, never interpolated into SQL.
            import json
            params["meta_filter"] = json.dumps(filter)
            where_clause = " WHERE metadata @> CAST(:meta_filter AS jsonb)"

        # Cosine distance <=>; similarity = 1 - distance (use CAST to avoid :q:: parsed as param)
        sql = text(
            f"""
            SELECT id, content, metadata,
                   (1 - (embedding <=> CAST(:q AS vector))) AS similarity
            FROM {self._table}
            {where_clause}
            ORDER BY embedding <=> CAST(:q AS vector)
            LIMIT :k
            """
        )
        async with self._session_factory() as session:
            result = await session.execute(sql, params)
            rows = result.mappings().all()

        out: list[tuple[Document, float]] = []
        for row in rows:
            meta = row["metadata"] or {}
            if not isinstance(meta, dict):
                meta = dict(meta) if meta else {}
            meta_str = {str(k): str(v) for k, v in meta.items()}
            doc = Document(content=row["content"], metadata=meta_str)
            out.append((doc, float(row["similarity"])))
        return out

    async def hybrid_search_with_score(
        self,
        query_embedding: list[float],
        query_text: str,
        *,
        k: int = 5,
        filters: list[dict] | None = None,
        rrf_k: int = 60,
        candidates: int | None = None,
    ) -> list[tuple[Document, float]]:
        """Full-text (websearch_to_tsquery) + vector candidates merged with RRF.

        ``filters`` are OR-ed JSONB containment filters (one per knowledge base).
        Returned score is the RRF score.
        """
        n = candidates or max(k * 4, 20)
        scope, params = _filters_clause(filters or [])
        params = {**params, "q": _embedding_to_pg(query_embedding), "n": n, "qt": query_text}
        tsquery = f"websearch_to_tsquery('{FTS_CONFIG}', :qt)"
        fts_where = f"{FTS_COLUMN} @@ {tsquery}" + (f" AND {scope}" if scope else "")
        vec_where = f"WHERE {scope}" if scope else ""
        select = f"SELECT id, content, metadata FROM {self._table}"
        fts_sql = text(
            f"{select} WHERE {fts_where} "
            f"ORDER BY ts_rank_cd({FTS_COLUMN}, {tsquery}) DESC, id LIMIT :n"
        )
        vec_sql = text(
            f"{select} {vec_where} ORDER BY embedding <=> CAST(:q AS vector), id LIMIT :n"
        )
        async with self._session_factory() as session:
            fts_rows = (await session.execute(fts_sql, params)).mappings().all()
            vec_rows = (await session.execute(vec_sql, params)).mappings().all()
        by_id = {str(r["id"]): r for r in [*vec_rows, *fts_rows]}
        fused = reciprocal_rank_fusion(
            [[str(r["id"]) for r in fts_rows], [str(r["id"]) for r in vec_rows]], k=rrf_k
        )
        return [(_row_to_document(by_id[str(i)]), score) for i, score in fused[:k]]

    async def delete(self, ids: list[str]) -> bool:
        if not ids:
            return True
        async with self._session_factory() as session:
            await session.execute(
                text(f"DELETE FROM {self._table} WHERE id = ANY(:ids)"),
                {"ids": ids},
            )
            await session.commit()
        return True

    async def close(self) -> None:
        """Close the engine (e.g. on app shutdown)."""
        await self._engine.dispose()


def _metadata_to_json(meta: dict) -> str:
    """Serialize metadata dict to JSON string for jsonb."""
    import json
    return json.dumps(meta)
