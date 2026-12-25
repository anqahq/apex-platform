"""Re-embed knowledge bases after changing the embedding model.

Usage: python -m apex.cli.reembed --kb <uuid> | --all

Required after switching embedding models (e.g. MiniLM -> bge-small): the dimension may
match but the vector spaces differ, so old vectors are meaningless. Needs a persistent
vector store (VECTOR_STORE_TYPE=pgvector).
"""

import argparse
import asyncio
import logging
import sys
from collections.abc import Sequence
from uuid import UUID

from apex.core.config import settings
from apex.core.database import AsyncSessionLocal, close_db
from apex.ml.rag.embeddings import create_embedding_service_from_settings
from apex.repositories.embedding_meta_repository import EmbeddingMetaRepository
from apex.repositories.knowledge_repository import KnowledgeBaseRepository
from apex.services.reembed_service import iter_knowledge_base_ids, reembed_knowledge_base
from apex.storage.vector_store import create_vector_store

logger = logging.getLogger(__name__)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="apex.cli.reembed", description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--kb", type=UUID, help="knowledge base id")
    target.add_argument("--all", action="store_true", help="every knowledge base")
    return parser.parse_args(argv)


async def run(kb_id: UUID | None, all_kbs: bool) -> int:
    if (settings.vector_store_type or "").strip().lower() == "memory":
        print("Refusing to run with VECTOR_STORE_TYPE=memory: vectors would not persist.", file=sys.stderr)
        return 2
    vector_store = create_vector_store()
    embedding_service = create_embedding_service_from_settings()
    failed = 0
    async with AsyncSessionLocal() as session:
        ids = [kb_id] if kb_id else [i async for i in iter_knowledge_base_ids(KnowledgeBaseRepository(session))]
        for target in ids:
            result = await reembed_knowledge_base(session, target, vector_store, embedding_service)
            print(f"kb={target} chunks={result['chunks']} ready={result['ready']}")
            failed += result["chunks"] - result["ready"]
        if all_kbs and not failed:
            await EmbeddingMetaRepository(session).set_model(settings.embedding_model)
            await session.commit()
    await close_db()
    return 1 if failed else 0


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO)
    args = parse_args(argv)
    return asyncio.run(run(args.kb, args.all))


if __name__ == "__main__":
    sys.exit(main())
