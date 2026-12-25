"""Single wiring of ``ChatService``, shared by the API and the job worker."""

from __future__ import annotations

from typing import Any

from opentelemetry.trace import Tracer
from sqlalchemy.ext.asyncio import AsyncSession

from apex.repositories.agent_repository import AgentRepository
from apex.repositories.audit_log_repository import AuditLogRepository
from apex.repositories.chat_event_repository import ChatEventRepository
from apex.repositories.org_quota_repository import OrgQuotaRepository
from apex.repositories.tool_repository import AgentToolRepository, ToolRepository
from apex.repositories.webhook_repository import WebhookDeliveryRepository, WebhookRepository
from apex.jobs.enqueue import webhook_delivery_enqueuer
from apex.runtime import AgentRuntime
from apex.services.chat_service import ChatService
from apex.services.guardrail_service import GuardrailService
from apex.services.pii_detector import PiiDetector
from apex.services.quota_service import QuotaService
from apex.services.rag_tool_service import RAGToolService
from apex.services.webhook_service import WebhookService


def build_chat_service(
    db: AsyncSession,
    *,
    vector_store: Any,
    embedding_service: Any,
    runtime: AgentRuntime,
    conversation_state_store: Any = None,
    guardrail_service: GuardrailService | None = None,
    redis: Any = None,
    tracer: Tracer | None = None,
) -> ChatService:
    rag_tool_service = RAGToolService(
        tool_repository=ToolRepository(db),
        vector_retriever=vector_store,
        embedding_service=embedding_service,
        client=None,
    )
    webhook_service = WebhookService(
        webhook_repo=WebhookRepository(db),
        delivery_repo=WebhookDeliveryRepository(db),
        enqueue=webhook_delivery_enqueuer(db),
    )
    quota_service: QuotaService | None = None
    if redis is not None:
        quota_service = QuotaService(
            repo=OrgQuotaRepository(db),
            redis=redis,
            webhook_service=webhook_service,
        )
    return ChatService(
        agent_repo=AgentRepository(db),
        tool_repo=ToolRepository(db),
        agent_tool_repo=AgentToolRepository(db),
        rag_tool_service=rag_tool_service,
        conversation_state_store=conversation_state_store,
        chat_event_repo=ChatEventRepository(db),
        guardrail_service=guardrail_service,
        pii_detector=PiiDetector(),
        audit_log_repo=AuditLogRepository(db),
        webhook_service=webhook_service,
        quota_service=quota_service,
        runtime=runtime,
        tracer=tracer,
    )
