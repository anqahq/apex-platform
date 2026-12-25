"""
Schedule worker: polls for due agent schedules and fires them.

Run with: python -m apex.schedule_worker

Polls every 30 seconds. Sub-minute cron expressions are accepted but will fire
at most once per poll interval, not at true per-minute precision.
"""

from __future__ import annotations

import asyncio
import logging
import signal
from datetime import datetime, timezone

from dotenv import load_dotenv

load_dotenv(override=True)

from apex.core.config import settings
from apex.core.database import AsyncSessionLocal, close_db
from apex.ml.rag.embeddings import create_embedding_service_from_settings
from apex.repositories.agent_repository import AgentRepository
from apex.repositories.schedule_repository import ScheduleRepository
from apex.repositories.tool_repository import AgentToolRepository, ToolRepository
from apex.runtime.factory import build_runtime
from apex.services.chat_service import ChatService
from apex.services.rag_tool_service import RAGToolService
from apex.services.schedule_service import ScheduleService
from apex.storage.vector_store import create_vector_store
from apex.utils.logging import setup_logging

logger = logging.getLogger(__name__)

_shutdown = False
_POLL_INTERVAL = 30


def _handle_signal(_signum, _frame) -> None:
    global _shutdown
    _shutdown = True
    logger.info("Shutdown requested, finishing current cycle then exiting")


def _build_chat_service(session, vector_store, embedding_service) -> ChatService:
    rag_tool_service = RAGToolService(
        tool_repository=ToolRepository(session),
        vector_retriever=vector_store,
        embedding_service=embedding_service,
        client=None,
    )
    return ChatService(
        agent_repo=AgentRepository(session),
        tool_repo=ToolRepository(session),
        agent_tool_repo=AgentToolRepository(session),
        rag_tool_service=rag_tool_service,
        conversation_state_store=None,
        chat_event_repo=None,
        guardrail_service=None,
        runtime=build_runtime(),
    )


async def run_worker_loop(vector_store, embedding_service) -> None:
    while not _shutdown:
        now = datetime.now(timezone.utc)
        try:
            async with AsyncSessionLocal() as session:
                repo = ScheduleRepository(session)
                due = await repo.get_due(now)
                if due:
                    logger.info("Found %d due schedule(s)", len(due))
                    svc = ScheduleService(repo)
                    chat_service = _build_chat_service(session, vector_store, embedding_service)
                    for schedule in due:
                        try:
                            await svc.fire(schedule, chat_service)
                        except Exception:
                            logger.exception("Schedule %s failed — will retry next tick", schedule.id)
                await session.commit()
        except Exception:
            logger.exception("Unexpected error in schedule worker loop")

        await asyncio.sleep(_POLL_INTERVAL)


async def main() -> None:
    setup_logging(debug=settings.debug, log_level=settings.log_level)
    logger.info("Schedule worker starting")

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    logger.info("Loading embedding model: %s", settings.embedding_model)
    embedding_service = create_embedding_service_from_settings()
    await embedding_service.embed("warmup")
    logger.info("Embedding model ready")

    vector_store = create_vector_store()

    try:
        await run_worker_loop(vector_store, embedding_service)
    finally:
        await close_db()
        logger.info("Schedule worker stopped")


if __name__ == "__main__":
    asyncio.run(main())
