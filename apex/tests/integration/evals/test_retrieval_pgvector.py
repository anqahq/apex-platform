"""pgvector retrieval numbers; run in CI with `pytest -m retrieval_eval tests/integration/evals`."""

import json

import pytest

from apex.core.config import settings
from apex.evals.retrieval.harness import evaluate
from apex.ml.rag.embeddings import create_embedding_service_from_settings
from apex.storage.pgvector_store import PgVectorStore
from apex.storage.vector_store import ApexVectorStore

pytestmark = pytest.mark.retrieval_eval


async def test_pgvector_retrieval_metrics():
    backend = PgVectorStore(
        settings.database_url,
        table_name=settings.vector_embeddings_table,
        embedding_dimension=settings.embedding_dimension,
    )
    try:
        report = await evaluate(
            ApexVectorStore(backend),
            create_embedding_service_from_settings(),
            describe={
                "embedding_model": settings.embedding_model,
                "embedding_provider": settings.embedding_provider,
                "store": "pgvector",
            },
        )
    finally:
        await backend.close()
    print(json.dumps(report, indent=2))
    assert report["metrics"]["recall@5"] > 0.0
