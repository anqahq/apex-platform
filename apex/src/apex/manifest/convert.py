"""Pure conversion between a manifest and the agent config snapshot (no I/O)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping
from uuid import UUID

from apex.manifest.schema import Manifest, ManifestAgent, ManifestCase


@dataclass(frozen=True)
class Lookup:
    """Name -> id of what a manifest may reference in one organization."""

    models: Mapping[str, UUID]
    tools: Mapping[str, UUID]
    knowledge: Mapping[str, UUID]


@dataclass(frozen=True)
class ConfigResult:
    """A partial agent config holding only what the manifest sets, or the unknown names."""

    config: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


def _unknown(kind: str, names: list[str], known: Mapping[str, UUID]) -> list[str]:
    return [f"{kind} not found: {name}" for name in names if name not in known]


def manifest_to_config(manifest: Manifest, lookup: Lookup) -> ConfigResult:
    """Snapshot-shaped config of the keys the manifest sets; names are resolved through ``lookup``.

    Keys the manifest omits are absent, so merging the result over a live config keeps them.
    """
    agent = manifest.agent
    errors = [
        *(_unknown("model", [agent.model], lookup.models) if agent.model else []),
        *_unknown("tool", agent.tools or [], lookup.tools),
        *_unknown("knowledge base", agent.knowledge or [], lookup.knowledge),
    ]
    if errors:
        return ConfigResult(errors=errors)
    config: dict[str, Any] = {
        key: value
        for key, value in (
            ("system_message", agent.instructions),
            ("temperature", agent.temperature),
            ("max_tokens", agent.max_tokens),
            ("guardrail_config", agent.guardrails),
            ("model_ref_id", str(lookup.models[agent.model]) if agent.model else None),
            (
                "tool_ids",
                None if agent.tools is None else [str(lookup.tools[n]) for n in agent.tools],
            ),
            (
                "knowledge_base_ids",
                None
                if agent.knowledge is None
                else [str(lookup.knowledge[n]) for n in agent.knowledge],
            ),
        )
        if value is not None
    }
    return ConfigResult(config=config)


def _names(ids: list[Any], by_id: Mapping[str, str]) -> list[str]:
    return [by_id[str(i)] for i in ids if str(i) in by_id]


def agent_to_manifest(
    name: str,
    config: Mapping[str, Any],
    models: Mapping[str, str],
    tools: Mapping[str, str],
    knowledge: Mapping[str, str],
) -> ManifestAgent:
    """Agent section for an agent config snapshot; ``models``/``tools``/``knowledge`` map id -> name."""
    return ManifestAgent(
        name=name,
        instructions=config.get("system_message"),
        model=models.get(str(config.get("model_ref_id"))),
        temperature=config.get("temperature"),
        max_tokens=config.get("max_tokens"),
        tools=_names(config.get("tool_ids") or [], tools),
        knowledge=_names(config.get("knowledge_base_ids") or [], knowledge),
        guardrails=config.get("guardrail_config"),
    )


def case_to_messages(case: ManifestCase) -> list[dict[str, Any]]:
    """Stored form of a case: its user turns, plus the reference answer flagged as such."""
    messages: list[dict[str, Any]] = [{"role": "user", "content": turn} for turn in case.turns]
    if case.reference is not None:
        messages.append({"role": "assistant", "content": case.reference, "reference": True})
    return messages


def messages_to_case(label: str, messages: list[dict[str, Any]] | None) -> ManifestCase | None:
    """Inverse of ``case_to_messages``; None when the conversation has no user turn."""
    turns = [
        m["content"]
        for m in messages or []
        if m.get("role") == "user" and isinstance(m.get("content"), str) and m["content"].strip()
    ]
    reference = next(
        (m["content"] for m in reversed(messages or []) if m.get("reference") is True), None
    )
    return ManifestCase(name=label, turns=turns, reference=reference) if turns else None
