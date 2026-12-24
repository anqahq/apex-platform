"""Integration tests for PII redaction wired into ChatService."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from apex.services.pii_detector import PiiDetector


# ── mock helpers ──────────────────────────────────────────────────────────────

def _make_agent(
    *,
    pii_input_action: str = "off",
    pii_output_action: str = "off",
    pii_categories: list[str] | None = None,
    pii_custom_patterns: list[str] | None = None,
) -> MagicMock:
    agent = MagicMock()
    agent.id = uuid4()
    agent.name = "Test Agent"
    agent.organization_id = uuid4()
    agent.system_message = None
    agent.max_iterations = 3
    agent.temperature = None
    agent.max_tokens = None
    agent.guardrail_config = None
    agent.accepted_mime_types = None
    agent.agent_tools = []
    agent.self_querying_enabled = False
    agent.pii_config = {
        "input_action": pii_input_action,
        "output_action": pii_output_action,
        "categories": pii_categories or [],
        "custom_patterns": pii_custom_patterns or [],
    }
    # model_ref chain
    conn = MagicMock()
    conn.provider = "mock"
    conn.connection_type = "mock"
    conn.auth_type = "none"
    conn.api_key_env_var = None
    conn.base_url = None
    conn.config = {}
    model_ref = MagicMock()
    model_ref.connection = conn
    model_ref.runtime_id = "mock-model"
    agent.model_ref = model_ref
    agent.model_ref_id = uuid4()
    return agent


def _make_conduit_result(content: str) -> MagicMock:
    usage = MagicMock()
    usage.input_tokens = 10
    usage.output_tokens = 10
    usage.total_tokens = 20
    usage.cache_read_tokens = 0
    usage.cache_creation_tokens = 0

    response = MagicMock()
    response.extract_content.return_value = content
    response.usage = usage

    result = MagicMock()
    result.response = response
    result.iterations = 1
    result.tool_calls_made = []
    result.messages = []
    return result


def _patch_chat_service_deps(agent: MagicMock, llm_response: str):
    """Return a dict of patch targets → mocked values."""
    agent_repo = AsyncMock()
    agent_repo.get_with_tools = AsyncMock(return_value=agent)

    conduit_result = _make_conduit_result(llm_response)
    agent_instance = AsyncMock()
    agent_instance.ainvoke = AsyncMock(return_value=conduit_result)

    mock_model = MagicMock()
    mock_model.__aenter__ = AsyncMock(return_value=mock_model)
    mock_model.__aexit__ = AsyncMock(return_value=None)

    return {
        "agent_repo": agent_repo,
        "agent_instance": agent_instance,
        "mock_model": mock_model,
    }


async def _run_chat(
    agent: MagicMock,
    user_message: str,
    llm_response: str,
    pii_detector: PiiDetector | None = None,
    audit_log_repo=None,
) -> dict[str, Any]:
    from apex.services.chat_service import ChatService

    deps = _patch_chat_service_deps(agent, llm_response)

    tool_repo = AsyncMock()
    agent_tool_repo = AsyncMock()
    rag_service = AsyncMock()

    svc = ChatService(
        agent_repo=deps["agent_repo"],
        tool_repo=tool_repo,
        agent_tool_repo=agent_tool_repo,
        rag_tool_service=rag_service,
        pii_detector=pii_detector,
        audit_log_repo=audit_log_repo,
    )

    with (
        patch("apex.services.chat_service.create_conduit_model", return_value=deps["mock_model"]),
        patch("apex.services.chat_service.make_agent", return_value=deps["agent_instance"]),
    ):
        return await svc.chat(
            agent_id=agent.id,
            user_message=user_message,
            organization_id=agent.organization_id,
            principal=str(uuid4()),
        )


# ── tests ─────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_pii_off_is_noop():
    """With pii off, messages pass through unchanged."""
    agent = _make_agent(pii_input_action="off", pii_output_action="off")
    response = await _run_chat(
        agent,
        user_message="My email is test@example.com",
        llm_response="Got it!",
        pii_detector=PiiDetector(),
    )
    assert response["content"] == "Got it!"


@pytest.mark.asyncio
async def test_input_redact_strips_email_before_llm(monkeypatch):
    """With input_action=redact, email is replaced before the model sees it."""
    agent = _make_agent(pii_input_action="redact", pii_categories=["email"])

    captured_message: list[str] = []

    from apex.services import chat_service as cs_mod
    original_make_agent = __builtins__  # not used

    async def capture_invoke(content, **kw):
        captured_message.append(str(content))
        return _make_conduit_result("Redacted reply")

    from unittest.mock import patch as _patch
    with _patch("apex.services.chat_service.create_conduit_model") as mock_create, \
         _patch("apex.services.chat_service.make_agent") as mock_make_agent:

        deps = _patch_chat_service_deps(agent, "Redacted reply")
        mock_create.return_value = deps["mock_model"]

        agent_instance = AsyncMock()
        agent_instance.ainvoke = AsyncMock(side_effect=capture_invoke)
        mock_make_agent.return_value = agent_instance

        from apex.services.chat_service import ChatService
        svc = ChatService(
            agent_repo=deps["agent_repo"],
            tool_repo=AsyncMock(),
            agent_tool_repo=AsyncMock(),
            rag_tool_service=AsyncMock(),
            pii_detector=PiiDetector(),
        )
        await svc.chat(
            agent_id=agent.id,
            user_message="Email me at alice@corp.com",
            organization_id=agent.organization_id,
            principal=str(uuid4()),
        )

    # The content passed to ainvoke should not contain the raw email
    assert len(captured_message) == 1
    assert "alice@corp.com" not in captured_message[0]
    assert "REDACTED" in captured_message[0]


@pytest.mark.asyncio
async def test_input_block_raises_on_pii():
    """With input_action=block, a message containing PII raises ValueError."""
    agent = _make_agent(pii_input_action="block", pii_categories=["email"])
    with pytest.raises(ValueError, match="blocked"):
        await _run_chat(
            agent,
            user_message="Send to boss@secret.com",
            llm_response="ignored",
            pii_detector=PiiDetector(),
        )


@pytest.mark.asyncio
async def test_input_block_passes_clean_message():
    """With input_action=block, a message without PII goes through normally."""
    agent = _make_agent(pii_input_action="block", pii_categories=["email"])
    response = await _run_chat(
        agent,
        user_message="Hello, how are you?",
        llm_response="Great!",
        pii_detector=PiiDetector(),
    )
    assert response["content"] == "Great!"


@pytest.mark.asyncio
async def test_output_redact_strips_email_from_response():
    """With output_action=redact, email in the LLM response is redacted."""
    agent = _make_agent(pii_output_action="redact", pii_categories=["email"])
    response = await _run_chat(
        agent,
        user_message="Who should I contact?",
        llm_response="Please reach out to hr@company.com for assistance.",
        pii_detector=PiiDetector(),
    )
    assert "hr@company.com" not in response["content"]
    assert "REDACTED" in response["content"]


@pytest.mark.asyncio
async def test_output_block_replaces_with_safe_message():
    """With output_action=block, a response containing PII is replaced."""
    agent = _make_agent(pii_output_action="block", pii_categories=["email"])
    response = await _run_chat(
        agent,
        user_message="Give me a contact",
        llm_response="Here is the email: admin@company.com",
        pii_detector=PiiDetector(),
    )
    assert "admin@company.com" not in response["content"]
    assert "personal information" in response["content"].lower()


@pytest.mark.asyncio
async def test_audit_log_written_on_redaction():
    """Audit log receives counts but never raw PII values."""
    agent = _make_agent(pii_input_action="redact", pii_categories=["email"])
    audit_repo = AsyncMock()

    await _run_chat(
        agent,
        user_message="Email: hr@example.com",
        llm_response="OK",
        pii_detector=PiiDetector(),
        audit_log_repo=audit_repo,
    )

    audit_repo.create.assert_awaited_once()
    payload = audit_repo.create.call_args.kwargs["payload"]
    assert payload["direction"] == "input"
    assert payload["counts"]["email"] == 1
    # Raw PII must never appear in the audit payload
    assert "hr@example.com" not in str(payload)


@pytest.mark.asyncio
async def test_no_pii_no_audit_log():
    """No audit entry written when no PII is detected."""
    agent = _make_agent(pii_input_action="redact", pii_categories=["email"])
    audit_repo = AsyncMock()

    await _run_chat(
        agent,
        user_message="Hello there",
        llm_response="Hi!",
        pii_detector=PiiDetector(),
        audit_log_repo=audit_repo,
    )

    audit_repo.create.assert_not_awaited()


@pytest.mark.asyncio
async def test_community_path_unchanged_when_no_pii_config():
    """Agents without pii_config are unaffected (community guardrail path untouched)."""
    agent = _make_agent()
    agent.pii_config = None  # community agent — no PII config

    response = await _run_chat(
        agent,
        user_message="My SSN is 123-45-6789",
        llm_response="That is sensitive info!",
        pii_detector=PiiDetector(),
    )
    # Without pii_config the SSN passes through unredacted
    assert response["content"] == "That is sensitive info!"
