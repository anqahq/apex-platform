"""Runtime-level LLM message logging (log level and content preview configurable)."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from apex.runtime.contract import ChatMessage, Usage

LLM_LOGGER_NAME = "apex.services.chat_service.llm"


@dataclass(frozen=True)
class LlmLogConfig:
    """Where and how much to log: the logger, its level and the content preview length."""

    logger: logging.Logger = logging.getLogger(LLM_LOGGER_NAME)
    level: int = logging.DEBUG
    content_max_len: int = 500


def content_preview(content: Any, max_len: int = 400) -> str:
    """Safe string preview of message content."""
    s = content if isinstance(content, str) else str(content)
    return s[:max_len] + "..." if len(s) > max_len else s


def message_summary(message: ChatMessage, max_len: int = 400) -> dict[str, Any]:
    """Summarize a message for structured logging."""
    out: dict[str, Any] = {"role": message.role, "content": content_preview(message.content, max_len)}
    if message.tool_call_id:
        out["tool_call_id"] = message.tool_call_id
    if message.tool_calls:
        out["tool_calls"] = [{"id": tc.id, "name": tc.name} for tc in message.tool_calls]
    return out


def log_llm_request(cfg: LlmLogConfig, messages: Sequence[ChatMessage]) -> None:
    """Log the messages sent to the provider."""
    if not cfg.logger.isEnabledFor(cfg.level):
        return
    cfg.logger.log(
        cfg.level,
        "LLM request: %d message(s) -> provider",
        len(messages),
        extra={"llm_messages": [message_summary(m, cfg.content_max_len) for m in messages]},
    )
    for i, m in enumerate(messages):
        preview = content_preview(m.content, cfg.content_max_len)
        if m.tool_calls:
            cfg.logger.log(
                cfg.level,
                "  [%d] %s: %s | tool_calls=%s",
                i,
                m.role,
                preview,
                [tc.name for tc in m.tool_calls],
            )
        else:
            cfg.logger.log(cfg.level, "  [%d] %s: %s", i, m.role, preview)


def log_llm_response(cfg: LlmLogConfig, message: ChatMessage, usage: Usage | None) -> None:
    """Log the provider's reply and its token usage."""
    if not cfg.logger.isEnabledFor(cfg.level):
        return
    preview = content_preview(message.content, cfg.content_max_len)
    if message.tool_calls:
        cfg.logger.log(
            cfg.level,
            "LLM response: %s | tool_calls=%s",
            preview,
            [tc.name for tc in message.tool_calls],
        )
    else:
        cfg.logger.log(cfg.level, "LLM response: %s", preview)
    if usage:
        cfg.logger.log(
            cfg.level, "  usage: in=%s out=%s", usage.input_tokens, usage.output_tokens
        )


def log_llm_error(cfg: LlmLogConfig, error: BaseException) -> None:
    """Log a failed provider call."""
    cfg.logger.error("LLM error: %s", error, exc_info=error)
