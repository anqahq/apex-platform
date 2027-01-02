"""Chat interaction handling service."""

import logging
import time
from contextlib import AsyncExitStack
from datetime import datetime
from typing import Any, Optional
from uuid import UUID, uuid4

from opentelemetry.trace import Span, Tracer

from apex.models.connection import Connection
from apex.repositories.audit_log_repository import AuditLogRepository
from apex.services.guardrail_service import GuardrailService
from apex.services.pii_detector import PiiDetector
from apex.repositories.agent_repository import AgentRepository
from apex.repositories.chat_event_repository import REPLAY_SOURCE, ChatEventRepository
from apex.repositories.tool_repository import AgentToolRepository, ToolRepository
from apex.services.agent_overlay import AgentView
from apex.services.api_tool_service import ApiToolService
from apex.services.rag_tool_service import RAGToolService
from apex.storage.conversation_state import (
    ConversationState,
    ConversationStateMetadata,
)
from apex.core.config import settings
from apex.core.error_safety import log_exc_info, redact_secrets, safe_error_message
from apex.core.exceptions import InputBlockedError, ProcessingError, ValidationError
from apex.runtime.providers import is_keyless_provider
from apex.services.connection_keys import ConnectionKeyHealth, guard_connection_url, is_auth_failure, resolve_connection_key
from apex.storage.conversation_state_store import ConversationStateStore
from apex.runtime import (
    AgentRuntime,
    ChatMessage,
    ModelSpec,
    RunRequest,
    ToolSpec,
    Usage,
    user_content,
)
from apex.runtime.factory import build_runtime
from apex.runtime.tracing import (
    CHAT_SPAN,
    chat_attributes,
    noop_tracer,
    record_error,
    set_attributes,
    usage_attributes,
)

logger = logging.getLogger(__name__)

_KB_SYNC_TOOL_PREFIX = "kb-rag-"


class ChatService:
    """Service for handling chat interactions with agents."""

    def __init__(
        self,
        agent_repo: AgentRepository,
        tool_repo: ToolRepository,
        agent_tool_repo: AgentToolRepository,
        rag_tool_service: RAGToolService,
        conversation_state_store: ConversationStateStore | None = None,
        api_tool_service: ApiToolService | None = None,
        chat_event_repo: ChatEventRepository | None = None,
        guardrail_service: GuardrailService | None = None,
        pii_detector: PiiDetector | None = None,
        audit_log_repo: AuditLogRepository | None = None,
        webhook_service=None,
        quota_service=None,
        runtime: AgentRuntime | None = None,
        tracer: Tracer | None = None,
        key_health: ConnectionKeyHealth | None = None,
    ):
        """Initialize chat service.

        Args:
            agent_repo: Agent repository
            tool_repo: Tool repository
            agent_tool_repo: AgentTool repository
            rag_tool_service: RAG tool service for creating tool specs
            conversation_state_store: Optional Redis store for conversation state (messages + metadata)
            chat_event_repo: Optional repository for recording monitoring events
            pii_detector: Optional PII detector for enterprise redaction
            audit_log_repo: Optional audit log repository for PII redaction events
        """
        self.agent_repo = agent_repo
        self.tool_repo = tool_repo
        self.agent_tool_repo = agent_tool_repo
        self.rag_tool_service = rag_tool_service
        self.conversation_state_store = conversation_state_store
        self.api_tool_service = api_tool_service or ApiToolService()
        self.chat_event_repo = chat_event_repo
        self.guardrail_service = guardrail_service
        self.pii_detector = pii_detector
        self.audit_log_repo = audit_log_repo
        self.key_health = key_health
        self.webhook_service = webhook_service
        self.quota_service = quota_service
        self.tracer: Tracer = tracer or noop_tracer()
        self.runtime: AgentRuntime = runtime or build_runtime(tracer=self.tracer)

    def _model_spec(
        self, connection: Connection, runtime_id: str, model_config: dict[str, Any] | None = None
    ) -> ModelSpec:
        """Build a ModelSpec from Connection + ModelRef runtime id."""
        provider = (connection.provider or "").lower()
        conn_type = (connection.connection_type or "").lower()
        guard_connection_url(connection)
        api_key = resolve_connection_key(connection)
        config = connection.config or {}
        return ModelSpec(
            provider=conn_type if is_keyless_provider(conn_type) else provider,
            model_id=runtime_id,
            api_key=api_key,
            base_url=connection.base_url,
            api_version=config.get("api_version"),
            config=model_config or {},
        )

    async def chat(
        self,
        agent_id: UUID,
        user_message: str,
        organization_id: UUID,
        principal: str,
        conversation_id: Optional[UUID] = None,
        attachments: Optional[list[dict]] = None,
        source: str = "portal",
        token_id: Optional[UUID] = None,
        agent_view: Optional[AgentView] = None,
    ):
        """Chat with an agent; see ``_chat``. Owns the scoped model client for the request."""
        with self.tracer.start_as_current_span(
            CHAT_SPAN, record_exception=False, set_status_on_exception=False
        ) as span:
            async with AsyncExitStack() as stack:
                set_attributes(span, chat_attributes(organization_id, agent_id, conversation_id))
                try:
                    return await self._chat(
                        span,
                        stack,
                        agent_id,
                        user_message,
                        organization_id,
                        principal,
                        conversation_id=conversation_id,
                        attachments=attachments,
                        source=source,
                        token_id=token_id,
                        agent_view=agent_view,
                    )
                except BaseException as e:
                    record_error(span, e)
                    raise

    async def _chat(
        self,
        span: Span,
        stack: AsyncExitStack,
        agent_id: UUID,
        user_message: str,
        organization_id: UUID,
        principal: str,
        conversation_id: Optional[UUID] = None,
        attachments: Optional[list[dict]] = None,
        source: str = "portal",
        token_id: Optional[UUID] = None,
        agent_view: Optional[AgentView] = None,
    ):
        """Chat with an agent.

        Args:
            agent_id: Agent ID
            user_message: User message
            organization_id: Organization ID (for authorization)
            principal: Conversation namespace key — str(user_id) for internal sessions,
                       "agent:{id}:sess:{sid}" for public/external sessions.
            conversation_id: Optional conversation ID for continuing a conversation
            source: Traffic source label recorded in ChatEvent (portal/widget/api/slack)
            token_id: AgentPublicToken.id for external sessions; None for internal
            agent_view: Config to run instead of the stored agent (replay); the agent row is
                still loaded for the organization check and is never changed

        Returns:
            Chat response with assistant message and metadata

        Raises:
            ValueError: If agent not found, unauthorized, or model creation fails
        """
        # Load conversation state when continuing a conversation
        state: ConversationState | None = None
        initial_messages: list[ChatMessage] = []
        if conversation_id and self.conversation_state_store:
            state = await self.conversation_state_store.get(principal, conversation_id)
            if state and state.messages:
                initial_messages = [ChatMessage.from_stored(m) for m in state.messages]

        # Get agent with tools
        stored = await self.agent_repo.get_with_tools(agent_id)
        if not stored:
            raise ValidationError(f"Agent {agent_id} not found")
        if stored.organization_id != organization_id:
            raise ValidationError(f"Agent {agent_id} does not belong to organization {organization_id}")
        replay = source == REPLAY_SOURCE
        agent: Any = agent_view if agent_view is not None else stored

        if self.quota_service:
            await self.quota_service.check(organization_id)

        if attachments:
            allowed = agent.accepted_mime_types or []
            if not allowed:
                raise ValidationError("This agent does not accept file attachments")
            for att in attachments:
                if att.get("media_type") not in allowed:
                    raise ValidationError(
                        f"Attachment type '{att.get('media_type')}' is not accepted by this agent"
                    )

        logger.info(f"Chatting with agent {agent_id} ({agent.name})")

        # Open the scoped model client (shared by guardrails, PII scan and RAG tools)
        try:
            if not agent.model_ref or not agent.model_ref.connection:
                raise ValidationError("Agent has no model_ref/connection configured")
            model_spec = self._model_spec(
                connection=agent.model_ref.connection,
                runtime_id=agent.model_ref.runtime_id,
                model_config=agent.model_ref.config,
            )
            client = await stack.enter_async_context(self.runtime.client(model_spec))
        except (ValueError, ValidationError) as e:
            logger.error("Failed to create model: %s", redact_secrets(str(e)))
            raise

        # Input guardrails — all checks (pattern-based + optional LLM off-topic) in one pass
        if self.guardrail_service and agent.guardrail_config:
            input_result = await self.guardrail_service.check_input(
                user_message, agent, organization_id, client=client
            )
            if not input_result.passed:
                raise InputBlockedError(input_result.reason or "Message blocked by guardrail.")

        # PII input scan (enterprise) — runs before message is sent to the model
        pii_cfg = getattr(agent, "pii_config", None) or {}
        pii_input_action = pii_cfg.get("input_action", "off")
        pii_output_action = pii_cfg.get("output_action", "off")
        pii_categories: list[str] = pii_cfg.get("categories") or []
        pii_custom_patterns: list[str] = pii_cfg.get("custom_patterns") or []
        _llm_cats = {"name", "address"}

        if self.pii_detector and pii_input_action != "off" and pii_categories:
            _needs_llm = bool(_llm_cats & set(pii_categories))
            input_pii = await self.pii_detector.scan(
                user_message,
                pii_categories,
                pii_custom_patterns,
                client=client if _needs_llm else None,
            )
            if pii_input_action == "block":
                if input_pii.found:
                    raise InputBlockedError(
                        "Message blocked: contains personal information that cannot be processed."
                    )
                if input_pii.llm_scan_failed:
                    raise ProcessingError(
                        "Message could not be checked for personal information; try again later."
                    )
            elif pii_input_action == "redact" and input_pii.found:
                user_message = input_pii.redacted
            if input_pii.summary:
                await self._audit_pii(
                    organization_id=organization_id,
                    principal=principal,
                    conversation_id=conversation_id,
                    direction="input",
                    counts=input_pii.summary,
                )

        # Load and convert tools
        tool_specs: list[ToolSpec] = []
        if agent.agent_tools:
            synced_kb_rag: list = []
            other_rag: list = []
            for agent_tool in agent.agent_tools:
                tool_model = agent_tool.tool
                if tool_model.tool_type == "api":
                    continue
                if tool_model.tool_type != "rag":
                    logger.warning(f"Tool type '{tool_model.tool_type}' not yet supported")
                    continue
                if tool_model.knowledge_base_id and tool_model.name.startswith(_KB_SYNC_TOOL_PREFIX):
                    synced_kb_rag.append(tool_model)
                else:
                    other_rag.append(tool_model)

            seen_kb: set = set()
            synced_ordered: list = []
            for tool_model in synced_kb_rag:
                kid = tool_model.knowledge_base_id
                if kid is not None and kid not in seen_kb:
                    seen_kb.add(kid)
                    synced_ordered.append(tool_model)

            self_querying = bool(getattr(agent, "self_querying_enabled", False))

            if len(synced_ordered) > 1:
                try:
                    merged = await self.rag_tool_service.create_merged_kb_rag_tool(
                        synced_ordered, client=client, self_querying_enabled=self_querying
                    )
                    tool_specs.append(merged)
                    logger.info(
                        "Loaded merged RAG tool for knowledge bases: %s",
                        [str(t.knowledge_base_id) for t in synced_ordered],
                    )
                except Exception as e:
                    logger.warning("Failed to load merged KB RAG tool: %s", e)
            elif len(synced_ordered) == 1:
                tm = synced_ordered[0]
                try:
                    tool_specs.append(
                        await self.rag_tool_service.create_tool_spec_from_db(
                            tm, client=client, self_querying_enabled=self_querying
                        )
                    )
                    logger.info("Loaded RAG tool: %s", tm.name)
                except Exception as e:
                    logger.warning("Failed to load tool %s: %s", tm.name, e)

            for tool_model in other_rag:
                try:
                    tool_specs.append(
                        await self.rag_tool_service.create_tool_spec_from_db(
                            tool_model, client=client, self_querying_enabled=self_querying
                        )
                    )
                    logger.info("Loaded RAG tool: %s", tool_model.name)
                except Exception as e:
                    logger.warning("Failed to load tool %s: %s", tool_model.name, e)

            for agent_tool in agent.agent_tools:
                tool_model = agent_tool.tool
                if tool_model.tool_type != "api":
                    continue
                try:
                    tool_specs.append(self.api_tool_service.create_tool_spec(tool_model, replay=replay))
                    logger.info("Loaded API tool: %s", tool_model.name)
                except Exception as e:
                    logger.warning("Failed to load API tool %s: %s", tool_model.name, e)

        # Run the agent through the runtime
        _invoke_start = time.monotonic()
        _invoke_error: Exception | None = None
        try:
            logger.info(
                "Sending to LLM: %s",
                user_message[:300] + "..." if len(user_message) > 300 else user_message,
            )
            request = RunRequest(
                model=model_spec,
                messages=[
                    *initial_messages,
                    ChatMessage(
                        role="user", content=user_content(user_message, attachments or [])
                    ),
                ],
                tools=tool_specs,
                system_message=agent.system_message,
                temperature=agent.temperature,
                max_tokens=agent.max_tokens,
                max_iterations=agent.max_iterations,
                deadline=settings.agent_deadline_seconds,
            )
            result = await self.runtime.run(request)
        except Exception as e:
            _invoke_error = e
            logger.error("Agent invocation failed: %s", redact_secrets(str(e)), exc_info=log_exc_info(e))
            if self.chat_event_repo:
                try:
                    await self.chat_event_repo.record(
                        organization_id=organization_id,
                        agent_id=agent_id,
                        conversation_id=str(conversation_id) if conversation_id else None,
                        input_tokens=None,
                        output_tokens=None,
                        total_tokens=None,
                        tool_names=[],
                        duration_ms=int((time.monotonic() - _invoke_start) * 1000),
                        success=False,
                        error_message=safe_error_message(e),
                        source=source,
                        token_id=token_id,
                    )
                except Exception:
                    pass
            if self.key_health and agent.model_ref and is_auth_failure(e):
                raise await self.key_health.mark_rejected(agent.model_ref.connection) from e
            raise ValidationError(safe_error_message(e)) from e

        if self.key_health:
            await self.key_health.mark_used(agent.model_ref.connection)

        # Extract response content
        response_content = result.text
        logger.info(
            "LLM response received: %s",
            response_content[:300] + "..." if len(response_content) > 300 else response_content,
        )

        # Output guardrails — truncate and detect low confidence
        low_confidence = False
        if self.guardrail_service and agent.guardrail_config:
            output_result = await self.guardrail_service.check_output(
                response_content, agent, organization_id
            )
            if output_result.modified_output is not None:
                response_content = output_result.modified_output
            low_confidence = output_result.low_confidence

        # PII output scan (enterprise) — runs after LLM, before persisting / returning
        if self.pii_detector and pii_output_action != "off" and pii_categories:
            _needs_llm = bool(_llm_cats & set(pii_categories))
            output_pii = await self.pii_detector.scan(
                response_content,
                pii_categories,
                pii_custom_patterns,
                client=client if _needs_llm else None,
            )
            if pii_output_action == "block":
                if output_pii.llm_scan_failed and not output_pii.found and replay:
                    if self.quota_service:
                        spent = Usage.aggregate([result.usage, client.usage()])
                        await self.quota_service.record(organization_id, spent.total_tokens)
                    raise ProcessingError(
                        "Response could not be checked for personal information; try again later."
                    )
                if output_pii.found or output_pii.llm_scan_failed:
                    response_content = (
                        "I'm sorry, the response was removed because it may contain personal information."
                    )
            elif pii_output_action == "redact" and output_pii.found:
                response_content = output_pii.redacted
            if output_pii.summary:
                await self._audit_pii(
                    organization_id=organization_id,
                    principal=principal,
                    conversation_id=conversation_id,
                    direction="output",
                    counts=output_pii.summary,
                )

        # Convert tool calls to response format, including the result each tool returned
        tool_calls_response = (
            [
                {
                    "id": tc.id,
                    "name": tc.name,
                    "arguments": tc.arguments,
                    "result": tc.result,
                }
                for tc in result.tool_calls
            ]
            or None
        )

        # Usage = sum over all model calls of this request: the agent loop plus nested
        # calls (RAG generation, guardrails, PII scans) made through the request's client
        usage = Usage.aggregate([result.usage, client.usage()])
        set_attributes(span, usage_attributes(usage))
        usage_response = {
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "total_tokens": usage.total_tokens,
            "cache_read_tokens": usage.cache_read_tokens,
            "cache_creation_tokens": usage.cache_creation_tokens,
        }

        # Generate message ID and timestamp
        message_id = str(uuid4())
        timestamp = datetime.utcnow().isoformat() + "Z"

        # Persist conversation state when conversation_id and store are present
        if conversation_id and self.conversation_state_store:
            now = datetime.utcnow().isoformat() + "Z"
            # New messages from this turn: new user message + assistant/tool messages from result
            new_from_result = result.messages[len(request.messages) :]
            new_user_dict = {"role": "user", "content": user_message}
            new_stored = [new_user_dict] + [m.to_stored() for m in new_from_result]
            if state is None:
                state = ConversationState(
                    messages=[],
                    metadata=ConversationStateMetadata(
                        conversation_id=str(conversation_id),
                        principal=principal,
                        agent_id=str(agent_id),
                        created_at=now,
                        last_activity_at=now,
                        message_count=0,
                    ),
                )
            state.messages.extend(new_stored)
            state.metadata.last_activity_at = now
            state.metadata.message_count = len(state.messages)
            await self.conversation_state_store.set(principal, conversation_id, state)

        if self.chat_event_repo:
            try:
                tool_names_used = [tc.name for tc in result.tool_calls]
                await self.chat_event_repo.record(
                    organization_id=organization_id,
                    agent_id=agent_id,
                    conversation_id=str(conversation_id) if conversation_id else None,
                    source=source,
                    token_id=token_id,
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    total_tokens=usage.total_tokens,
                    tool_names=tool_names_used,
                    duration_ms=int((time.monotonic() - _invoke_start) * 1000),
                    success=True,
                )
            except Exception:
                pass

        if self.quota_service:
            await self.quota_service.record(organization_id, usage.total_tokens)

        if self.webhook_service and not replay:
            await self.webhook_service.fire_event(
                org_id=organization_id,
                event="conversation.ended",
                data={
                    "agent_id": str(agent_id),
                    "conversation_id": str(conversation_id) if conversation_id else None,
                    "source": source,
                },
            )

        return {
            "id": message_id,
            "role": "assistant",
            "content": response_content,
            "timestamp": timestamp,
            "tool_calls": tool_calls_response,
            "iterations": result.iterations,
            "usage": usage_response,
            "low_confidence": low_confidence,
            "conversation_id": str(conversation_id) if conversation_id else None,
        }

    async def _audit_pii(
        self,
        *,
        organization_id: UUID,
        principal: str,
        conversation_id: Optional[UUID],
        direction: str,
        counts: dict,
    ) -> None:
        if not self.audit_log_repo:
            logger.info(
                "pii.redacted org=%s direction=%s counts=%s",
                organization_id,
                direction,
                counts,
            )
            return
        user_id = None
        try:
            user_id = UUID(principal)
        except (ValueError, AttributeError):
            pass
        try:
            await self.audit_log_repo.create(
                organization_id=organization_id,
                user_id=user_id,
                user_email="system",
                action="pii.redacted",
                resource_type="conversation",
                resource_id=str(conversation_id) if conversation_id else None,
                ip_address=None,
                user_agent=None,
                payload={"direction": direction, "counts": counts},
            )
        except Exception:
            logger.warning("Failed to write PII audit log entry")
