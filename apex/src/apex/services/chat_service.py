"""Chat interaction handling service."""

import asyncio
import logging
import os
import time
from datetime import datetime
from typing import Any, Optional
from uuid import UUID, uuid4

from apex.interceptors import LLMMessageLoggingInterceptor
from apex.models.connection import Connection
from apex.repositories.audit_log_repository import AuditLogRepository
from apex.services.guardrail_service import GuardrailService
from apex.services.pii_detector import PiiDetector
from apex.repositories.agent_repository import AgentRepository
from apex.repositories.chat_event_repository import ChatEventRepository
from apex.repositories.tool_repository import AgentToolRepository, ToolRepository
from apex.services.api_tool_service import ApiToolService
from apex.services.rag_tool_service import RAGToolService
from apex.storage.conversation_state import (
    ConversationState,
    ConversationStateMetadata,
)
from apex.services.model_factory import (
    create_conduit_model,
    ensure_provider_allowed,
    is_keyless_provider,
)
from apex.storage.conversation_state_store import ConversationStateStore
from conduit.agent import make_agent
from conduit.schema.messages import ImageBlock, ImageSource, Message as ConduitMessage, TextBlock
from conduit.schema.options import ChatOptions
from conduit.schema.responses import ToolCall as ConduitToolCall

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
    ):
        """Initialize chat service.

        Args:
            agent_repo: Agent repository
            tool_repo: Tool repository
            agent_tool_repo: AgentTool repository
            rag_tool_service: RAG tool service for creating conduit tools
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
        self.webhook_service = webhook_service
        self.quota_service = quota_service

    def _resolve_api_key(self, connection: Connection) -> str | None:
        """Resolve API key for a connection. Returns None for keyless providers."""
        auth_type = (connection.auth_type or "").lower()
        if auth_type == "none":
            return None

        provider = (connection.provider or "").lower()
        conn_type = (connection.connection_type or "").lower()
        ensure_provider_allowed(provider)

        # Keyless providers (Ollama, self-hosted): only look up a key if explicitly configured
        if is_keyless_provider(provider) or is_keyless_provider(conn_type):
            env_var = connection.api_key_env_var
            return os.getenv(env_var) if env_var else None

        env_var = connection.api_key_env_var or {
            "openai": "OPENAI_API_KEY",
            "anthropic": "ANTHROPIC_API_KEY",
            "groq": "GROQ_API_KEY",
            "azure_openai": "AZURE_OPENAI_API_KEY",
        }.get(provider)

        if not env_var:
            raise ValueError("No api_key_env_var configured for connection")

        api_key = os.getenv(env_var)
        if not api_key:
            raise ValueError(f"{env_var} environment variable not set for connection '{connection.name}'")

        return api_key

    def _create_model(
        self, connection: Connection, runtime_id: str, model_config: dict[str, Any] | None = None
    ):
        """Create a Conduit model instance from Connection + ModelRef runtime id."""
        provider = (connection.provider or "").lower()
        conn_type = (connection.connection_type or "").lower()
        api_key = self._resolve_api_key(connection)
        config = connection.config or {}
        return create_conduit_model(
            provider=conn_type if is_keyless_provider(conn_type) else provider,
            model_id=runtime_id,
            api_key=api_key,
            base_url=connection.base_url,
            api_version=config.get("api_version"),
            config=model_config,
        )

    @staticmethod
    def _stored_messages_to_conduit(messages: list[dict[str, Any]]) -> list[ConduitMessage]:
        """Convert stored message dicts to conduit Message list."""
        out: list[ConduitMessage] = []
        for m in messages:
            role = m.get("role", "user")
            content = m.get("content", "")
            if isinstance(content, list):
                content = content  # Conduit allows list (content blocks)
            tool_calls_raw = m.get("tool_calls")
            tool_calls = (
                [ConduitToolCall(**tc) for tc in tool_calls_raw]
                if isinstance(tool_calls_raw, list) and tool_calls_raw
                else None
            )
            out.append(
                ConduitMessage(
                    role=role,
                    content=content,
                    name=m.get("name"),
                    tool_call_id=m.get("tool_call_id"),
                    tool_calls=tool_calls,
                )
            )
        return out

    @staticmethod
    def _conduit_message_to_stored(msg: ConduitMessage) -> dict[str, Any]:
        """Convert conduit Message to stored dict (JSON-serializable)."""
        d: dict[str, Any] = {"role": msg.role, "content": msg.content}
        if msg.name is not None:
            d["name"] = msg.name
        if msg.tool_call_id is not None:
            d["tool_call_id"] = msg.tool_call_id
        if msg.tool_calls is not None:
            d["tool_calls"] = [
                tc.model_dump() if hasattr(tc, "model_dump") else tc
                for tc in msg.tool_calls
            ]
        return d

    @staticmethod
    def _build_user_content(message: str, attachments: list[dict]) -> str | list:
        if not attachments:
            return message
        blocks: list = [TextBlock(text=message)]
        for att in attachments:
            media_type = att.get("media_type", "")
            if media_type.startswith("image/") or media_type == "application/pdf":
                blocks.append(
                    ImageBlock(
                        source=ImageSource(
                            type="base64",
                            data=att["data"],
                            media_type=media_type,
                        )
                    )
                )
        return blocks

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

        Returns:
            Chat response with assistant message and metadata

        Raises:
            ValueError: If agent not found, unauthorized, or model creation fails
        """
        # Load conversation state when continuing a conversation
        state: ConversationState | None = None
        initial_messages: list[ConduitMessage] = []
        if conversation_id and self.conversation_state_store:
            state = await self.conversation_state_store.get(principal, conversation_id)
            if state and state.messages:
                initial_messages = self._stored_messages_to_conduit(state.messages)

        # Get agent with tools
        agent = await self.agent_repo.get_with_tools(agent_id)
        if not agent:
            raise ValueError(f"Agent {agent_id} not found")
        if agent.organization_id != organization_id:
            raise ValueError(f"Agent {agent_id} does not belong to organization {organization_id}")

        if self.quota_service:
            await self.quota_service.check(organization_id)

        if attachments:
            allowed = agent.accepted_mime_types or []
            if not allowed:
                raise ValueError("This agent does not accept file attachments")
            for att in attachments:
                if att.get("media_type") not in allowed:
                    raise ValueError(
                        f"Attachment type '{att.get('media_type')}' is not accepted by this agent"
                    )

        logger.info(f"Chatting with agent {agent_id} ({agent.name})")

        # Create model instance
        try:
            if not agent.model_ref or not agent.model_ref.connection:
                raise ValueError("Agent has no model_ref/connection configured")
            model = self._create_model(
                connection=agent.model_ref.connection,
                runtime_id=agent.model_ref.runtime_id,
                model_config=agent.model_ref.config,
            )
        except ValueError as e:
            logger.error(f"Failed to create model: {e}")
            raise

        # Input guardrails — all checks (pattern-based + optional LLM off-topic) in one pass
        if self.guardrail_service and agent.guardrail_config:
            input_result = await self.guardrail_service.check_input(
                user_message, agent, organization_id, model=model
            )
            if not input_result.passed:
                raise ValueError(input_result.reason or "Message blocked by guardrail.")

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
                model=model if _needs_llm else None,
            )
            if pii_input_action == "block":
                if input_pii.found or input_pii.llm_scan_failed:
                    raise ValueError(
                        "Message blocked: contains personal information that cannot be processed."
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
        conduit_tools: list = []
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
                        synced_ordered, chat_model=model, self_querying_enabled=self_querying
                    )
                    conduit_tools.append(merged)
                    logger.info(
                        "Loaded merged RAG tool for knowledge bases: %s",
                        [str(t.knowledge_base_id) for t in synced_ordered],
                    )
                except Exception as e:
                    logger.warning("Failed to load merged KB RAG tool: %s", e)
            elif len(synced_ordered) == 1:
                tm = synced_ordered[0]
                try:
                    conduit_tools.append(
                        await self.rag_tool_service.create_conduit_tool_from_db(
                            tm, chat_model=model, self_querying_enabled=self_querying
                        )
                    )
                    logger.info("Loaded RAG tool: %s", tm.name)
                except Exception as e:
                    logger.warning("Failed to load tool %s: %s", tm.name, e)

            for tool_model in other_rag:
                try:
                    conduit_tools.append(
                        await self.rag_tool_service.create_conduit_tool_from_db(
                            tool_model, chat_model=model, self_querying_enabled=self_querying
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
                    conduit_tools.append(self.api_tool_service.create_conduit_tool(tool_model))
                    logger.info("Loaded API tool: %s", tool_model.name)
                except Exception as e:
                    logger.warning("Failed to load API tool %s: %s", tool_model.name, e)

        # Create chat options
        chat_opts = ChatOptions()
        if agent.temperature is not None:
            chat_opts.temperature = agent.temperature
        if agent.max_tokens is not None:
            chat_opts.max_tokens = agent.max_tokens

        # Interceptor to log messages exchanged with the LLM (DEBUG for full exchange)
        llm_logger = logging.getLogger("apex.services.chat_service.llm")
        llm_logging_interceptor = LLMMessageLoggingInterceptor(
            logger=llm_logger,
            log_level=logging.DEBUG,
            content_max_len=500,
        )

        # Create agent and invoke
        _invoke_start = time.monotonic()
        _invoke_error: Exception | None = None
        try:
            logger.info(
                "Sending to LLM: %s",
                user_message[:300] + "..." if len(user_message) > 300 else user_message,
            )
            async with model:
                agent_instance = make_agent(
                    model=model,
                    tools=conduit_tools,
                    system_message=agent.system_message,
                    max_iterations=agent.max_iterations,
                    chat_opts=chat_opts,
                    interceptors=[llm_logging_interceptor],
                )
                user_content = self._build_user_content(user_message, attachments or [])
                result = await agent_instance.ainvoke(
                    user_content,  # type: ignore[arg-type]  # multimodal content blocks
                    initial_messages=initial_messages if initial_messages else None,
                )
        except Exception as e:
            _invoke_error = e
            logger.error(f"Agent invocation failed: {e}")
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
                        error_message=str(e),
                        source=source,
                        token_id=token_id,
                    )
                except Exception:
                    pass
            raise ValueError(f"Agent execution failed: {str(e)}")

        # Extract response content
        response_content = result.response.extract_content()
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
                model=model if _needs_llm else None,
            )
            if pii_output_action == "block":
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
        tool_calls_response = None
        if result.tool_calls_made:
            tool_result_map: dict[str, str] = {
                msg.tool_call_id: (msg.content if isinstance(msg.content, str) else str(msg.content))
                for msg in result.messages
                if msg.role == "tool" and msg.tool_call_id
            }
            tool_calls_response = [
                {
                    "id": tool_call.id,
                    "name": tool_call.function.name,
                    "arguments": tool_call.function.arguments,
                    "result": tool_result_map.get(tool_call.id),
                }
                for tool_call in result.tool_calls_made
            ]

        # Build usage response
        usage_response = None
        if result.response.usage:
            usage_response = {
                "input_tokens": result.response.usage.input_tokens,
                "output_tokens": result.response.usage.output_tokens,
                "total_tokens": result.response.usage.total_tokens,
                "cache_read_tokens": result.response.usage.cache_read_tokens,
                "cache_creation_tokens": result.response.usage.cache_creation_tokens,
            }

        # Generate message ID and timestamp
        message_id = str(uuid4())
        timestamp = datetime.utcnow().isoformat() + "Z"

        # Persist conversation state when conversation_id and store are present
        if conversation_id and self.conversation_state_store:
            now = datetime.utcnow().isoformat() + "Z"
            # New messages from this turn: new user message + assistant/tool messages from result
            num_prior = len(initial_messages)
            new_from_result = result.messages[(num_prior + 2) :]  # skip system, prior, new user
            new_user_dict = {"role": "user", "content": user_message}
            new_stored = [new_user_dict] + [
                self._conduit_message_to_stored(m) for m in new_from_result
            ]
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
                tool_names_used = (
                    [tc.function.name for tc in result.tool_calls_made]
                    if result.tool_calls_made
                    else []
                )
                await self.chat_event_repo.record(
                    organization_id=organization_id,
                    agent_id=agent_id,
                    conversation_id=str(conversation_id) if conversation_id else None,
                    source=source,
                    token_id=token_id,
                    input_tokens=result.response.usage.input_tokens if result.response.usage else None,
                    output_tokens=result.response.usage.output_tokens if result.response.usage else None,
                    total_tokens=result.response.usage.total_tokens if result.response.usage else None,
                    tool_names=tool_names_used,
                    duration_ms=int((time.monotonic() - _invoke_start) * 1000),
                    success=True,
                )
            except Exception:
                pass

        if self.quota_service and result.response.usage:
            tokens = result.response.usage.total_tokens or 0
            await self.quota_service.record(organization_id, tokens)

        if self.webhook_service:
            asyncio.create_task(self.webhook_service.fire_event(
                org_id=organization_id,
                event="conversation.ended",
                data={
                    "agent_id": str(agent_id),
                    "conversation_id": str(conversation_id) if conversation_id else None,
                    "source": source,
                },
            ))

        return {
            "id": message_id,
            "role": "assistant",
            "content": response_content,
            "timestamp": timestamp,
            "tool_calls": tool_calls_response,
            "iterations": result.iterations,
            "usage": usage_response,
            "low_confidence": low_confidence,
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
