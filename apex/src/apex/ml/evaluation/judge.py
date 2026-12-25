"""LLM-as-judge: score a single turn (user message + agent response) with no storage."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from typing import Any

from apex.runtime import AgentRuntime, ChatMessage, ModelClient, ModelSpec
from apex.runtime.factory import build_runtime
from apex.services.model_factory import ensure_provider_allowed, is_keyless_provider

logger = logging.getLogger(__name__)

# Default prompt template; placeholders: {{ user_message }}, {{ agent_response }}, {{ rubric }}, {{ tool_calls }}
DEFAULT_JUDGE_PROMPT_TEMPLATE = """You are an expert evaluator. Score the agent's response to the user on the given dimensions.

User message:
{{ user_message }}

Agent response:
{{ agent_response }}

Tool calls (if any):
{{ tool_calls }}

Rubric / dimensions to score (1-5, 1=poor, 5=excellent):
{{ rubric }}

Respond with a single JSON object only, no other text. Example:
{"scores": {"accuracy": 4, "helpfulness": 5, "tone": 4}, "comment": "Brief optional comment"}
"""

# For whole-conversation evaluation; placeholder: {{ full_transcript }}, {{ rubric }}
DEFAULT_CONVERSATION_JUDGE_PROMPT_TEMPLATE = """You are an expert evaluator. Score the following conversation between a user and an AI agent on the given dimensions. Consider the full flow: coherence, whether the agent addressed the user's needs over time, and overall quality.

Full conversation:
{{ full_transcript }}

Rubric / dimensions to score (1-5, 1=poor, 5=excellent):
{{ rubric }}

Respond with a single JSON object only, no other text. Example:
{"scores": {"overall_quality": 4, "helpfulness": 5, "coherence": 4}, "comment": "Brief optional comment"}
"""


@dataclass
class TurnInput:
    """One turn to evaluate: user message + agent response. Or full conversation when full_transcript is set."""

    user_message: str
    agent_response: str
    tool_calls_summary: str | None = None
    full_transcript: str | None = None


@dataclass
class JudgeResult:
    """Result of running the LLM judge on one turn. Caller persists; this module does not."""

    scores: dict[str, float | int]
    raw_output: str
    comment: str | None = None


@dataclass
class JudgeConfig:
    """Judge run-time config: model, provider, prompt template, rubric. From snapshot or settings."""

    model: str
    provider: str
    prompt_template: str
    rubric: dict[str, Any] | None = None
    api_key_env_var: str | None = None
    base_url: str | None = None
    api_version: str | None = None

    @classmethod
    def from_snapshot(cls, snapshot: dict[str, Any]) -> "JudgeConfig":
        """Build JudgeConfig from a run's judge_config_snapshot (and optional defaults)."""
        model = snapshot.get("model")
        provider = snapshot.get("provider")
        if not model:
            raise ValueError("judge_config_snapshot is missing required field: model")
        if not provider:
            raise ValueError("judge_config_snapshot is missing required field: provider")
        return cls(
            model=model,
            provider=provider.lower(),
            prompt_template=snapshot.get("prompt_template") or DEFAULT_JUDGE_PROMPT_TEMPLATE,
            rubric=snapshot.get("rubric"),
            api_key_env_var=snapshot.get("api_key_env_var"),
            base_url=snapshot.get("base_url"),
            api_version=snapshot.get("api_version"),
        )

    @classmethod
    def from_settings(cls) -> "JudgeConfig":
        """Build JudgeConfig from application settings (default judge)."""
        from apex.core.config import settings

        return cls(
            model=settings.judge_model,
            provider=settings.judge_provider.lower(),
            prompt_template=DEFAULT_JUDGE_PROMPT_TEMPLATE,
            rubric=None,
            api_key_env_var=settings.judge_api_key_env_var,
            base_url=None,
        )


def _resolve_judge_api_key(provider: str, api_key_env_var: str | None) -> str | None:
    """Resolve API key from env. Returns None for keyless providers with no explicit env var."""
    provider = provider.lower()
    ensure_provider_allowed(provider)
    if is_keyless_provider(provider):
        return os.getenv(api_key_env_var) if api_key_env_var else None
    env_var = api_key_env_var or {
        "openai": "OPENAI_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "groq": "GROQ_API_KEY",
        "azure_openai": "AZURE_OPENAI_API_KEY",
    }.get(provider, "OPENAI_API_KEY")
    return os.getenv(env_var)


def create_judge_model(config: JudgeConfig) -> ModelSpec:
    """Build the runtime ``ModelSpec`` for the judge from JudgeConfig."""
    if not config.model:
        raise ValueError("JudgeConfig.model is required")
    if not config.provider:
        raise ValueError("JudgeConfig.provider is required")
    if config.provider == "openai_compatible" and not (config.base_url or "").strip():
        raise ValueError("base_url is required for openai_compatible provider")
    return ModelSpec(
        provider=config.provider,
        model_id=config.model,
        api_key=_resolve_judge_api_key(config.provider, config.api_key_env_var),
        base_url=config.base_url,
        api_version=config.api_version,
    )


def _build_prompt(template: str, turn: TurnInput, rubric: dict[str, Any] | None) -> str:
    """Fill the judge prompt template with turn data and rubric."""
    rubric_str = json.dumps(rubric, indent=2) if rubric else "accuracy, helpfulness, tone (1-5 each)"
    if turn.full_transcript is not None:
        # Whole-conversation evaluation: use {{ full_transcript }} and {{ rubric }}
        prompt = template.replace("{{ full_transcript }}", turn.full_transcript).replace(
            "{{ rubric }}", rubric_str
        )
        # Replace turn-level placeholders so they don't appear literally
        prompt = (
            prompt.replace("{{ user_message }}", "(evaluating full conversation)")
            .replace("{{ agent_response }}", "(evaluating full conversation)")
            .replace("{{ tool_calls }}", "(evaluating full conversation)")
        )
        return prompt
    prompt = (
        template.replace("{{ user_message }}", turn.user_message)
        .replace("{{ agent_response }}", turn.agent_response)
        .replace("{{ rubric }}", rubric_str)
        .replace("{{ tool_calls }}", turn.tool_calls_summary or "(none)")
    )
    return prompt


def _parse_judge_response(content: str) -> JudgeResult:
    """Parse judge LLM response into scores and optional comment. Tolerates markdown code blocks."""
    raw = (content or "").strip()
    # Try to extract JSON from markdown code block if present
    if "```json" in raw:
        start = raw.find("```json") + 7
        end = raw.find("```", start)
        raw = raw[start:end].strip() if end > start else raw
    elif "```" in raw:
        start = raw.find("```") + 3
        end = raw.find("```", start)
        raw = raw[start:end].strip() if end > start else raw
    try:
        data = json.loads(raw)
        scores = data.get("scores")
        if not isinstance(scores, dict):
            scores = {}
        # Normalize to numbers
        scores = {k: (float(v) if isinstance(v, (int, float)) else 0) for k, v in scores.items()}
        comment = data.get("comment")
        if comment is not None:
            comment = str(comment).strip() or None
        return JudgeResult(scores=scores, raw_output=content, comment=comment)
    except json.JSONDecodeError as e:
        logger.warning("Judge response was not valid JSON: %s", e)
        return JudgeResult(scores={}, raw_output=content, comment=None)


async def run_judge(
    turn: TurnInput,
    config: JudgeConfig,
    *,
    client: ModelClient | None = None,
    runtime: AgentRuntime | None = None,
) -> JudgeResult:
    """Run the LLM judge on one turn or full conversation. No DB; caller persists.

    Pass a scoped ``client`` (``runtime.client(spec)``) to share one HTTP client across
    many concurrent calls; the caller owns its lifecycle. When omitted a single
    ``runtime.complete`` call with its own short-lived client is made.
    """
    template = config.prompt_template
    if turn.full_transcript is not None and "{{ full_transcript }}" not in template:
        template = DEFAULT_CONVERSATION_JUDGE_PROMPT_TEMPLATE
    prompt = _build_prompt(template, turn, config.rubric)
    messages = [ChatMessage(role="user", content=prompt)]
    if client is not None:
        result = await client.complete(messages, temperature=0.0, max_tokens=1024)
    else:
        result = await (runtime or build_runtime()).complete(
            create_judge_model(config), messages, temperature=0.0, max_tokens=1024
        )
    return _parse_judge_response(result.text)
