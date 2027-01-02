"""Detached agent views: an agent with a config (live, draft or version) laid over it.

``overlay_config`` is pure and never touches the ORM agent, so replaying a config cannot
flush a change to the agent row.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any, Optional
from uuid import UUID

from apex.core.exceptions import NotFoundError, ValidationError
from apex.models.agent import Agent
from apex.models.model_ref import ModelRef
from apex.models.tool import Tool
from apex.repositories.agent_repository import AgentRepository
from apex.repositories.agent_version_repository import AgentVersionRepository
from apex.repositories.model_ref_repository import ModelRefRepository
from apex.repositories.tool_repository import ToolRepository

KB_TOOL_PREFIX = "kb-rag-"

TARGET_LIVE = "live"
TARGET_DRAFT = "draft"
TARGET_SAVED = "saved"
_VERSION_PREFIX = "version:"


@dataclass(frozen=True)
class ToolLink:
    """Stands in for ``AgentTool``: chat reads ``.tool`` only."""

    tool: Tool


@dataclass(frozen=True)
class AgentView:
    """Read-only agent with the attributes ``ChatService`` reads."""

    id: UUID
    name: str
    organization_id: UUID
    model_ref: ModelRef
    agent_tools: tuple[ToolLink, ...]
    system_message: Optional[str]
    temperature: Optional[float]
    max_tokens: Optional[int]
    max_iterations: int
    guardrail_config: Optional[dict]
    pii_config: Optional[dict]
    config: Optional[dict]
    accepted_mime_types: Optional[list[str]]
    self_querying_enabled: bool


@dataclass(frozen=True)
class ReplayTarget:
    """A parsed ``target``: ``live``, ``draft`` or ``version:N``."""

    kind: str
    version: Optional[int] = None


def parse_target(raw: str) -> ReplayTarget:
    """Parse a run target; ``saved`` is not a replay target and is rejected here."""
    if raw in (TARGET_LIVE, TARGET_DRAFT):
        return ReplayTarget(raw)
    if raw.startswith(_VERSION_PREFIX):
        number = raw[len(_VERSION_PREFIX):]
        if number.isdigit() and int(number) >= 1:
            return ReplayTarget("version", int(number))
    raise ValueError("target must be 'saved', 'live', 'draft' or 'version:N'")


def view_of(agent: Agent) -> AgentView:
    return AgentView(
        id=agent.id,
        name=agent.name,
        organization_id=agent.organization_id,
        model_ref=agent.model_ref,
        agent_tools=tuple(ToolLink(at.tool) for at in agent.agent_tools),
        system_message=agent.system_message,
        temperature=agent.temperature,
        max_tokens=agent.max_tokens,
        max_iterations=agent.max_iterations,
        guardrail_config=agent.guardrail_config,
        pii_config=agent.pii_config,
        config=agent.config,
        accepted_mime_types=agent.accepted_mime_types,
        self_querying_enabled=agent.self_querying_enabled,
    )


_SCALAR_KEYS = (
    "system_message",
    "temperature",
    "max_tokens",
    "max_iterations",
    "guardrail_config",
    "pii_config",
    "config",
    "accepted_mime_types",
)


_NOT_NULL_KEYS = ("name", "self_querying_enabled")


def replaces_tools(cfg: dict) -> bool:
    return "tool_ids" in cfg or "knowledge_base_ids" in cfg


def overlay_config(
    agent: Agent,
    cfg: dict[str, Any],
    *,
    model_ref: Optional[ModelRef] = None,
    tools: Sequence[Tool] = (),
) -> AgentView:
    """``agent`` as a view with the keys present in ``cfg`` applied.

    ``model_ref`` and ``tools`` are the already-loaded rows for ``cfg["model_ref_id"]`` and
    for its tool and knowledge-base ids; a config with either id list replaces every tool.
    """
    view = view_of(agent)
    changes: dict[str, Any] = {k: cfg[k] for k in _SCALAR_KEYS if k in cfg}
    changes.update({k: cfg[k] for k in _NOT_NULL_KEYS if cfg.get(k) is not None})
    if model_ref is not None:
        changes["model_ref"] = model_ref
    if replaces_tools(cfg):
        changes["agent_tools"] = tuple(ToolLink(t) for t in tools)
    return replace(view, **changes)


def kb_tool(knowledge_base_id: UUID, name: str, organization_id: UUID) -> Tool:
    """The RAG tool ``_sync_kb_tools`` would create when none is stored, built in memory and never added to a session."""
    return Tool(
        name=f"{KB_TOOL_PREFIX}{knowledge_base_id}",
        description=f"Search {name}",
        tool_type="rag",
        knowledge_base_id=knowledge_base_id,
        config={},
        organization_id=organization_id,
    )


@dataclass(frozen=True)
class ResolvedTarget:
    view: AgentView
    version_number: Optional[int] = None


@dataclass
class AgentConfigResolver:
    """Loads what a target config refers to (model ref, tools, KBs) and builds the view."""

    agent_repo: AgentRepository
    model_ref_repo: ModelRefRepository
    tool_repo: ToolRepository
    version_repo: AgentVersionRepository

    async def resolve(self, agent_id: UUID, organization_id: UUID, target: str) -> ResolvedTarget:
        parsed = parse_target(target)
        agent = await self.agent_repo.get_with_tools(agent_id)
        if not agent or agent.organization_id != organization_id:
            raise NotFoundError(f"Agent {agent_id} not found")
        if parsed.kind == TARGET_LIVE:
            return ResolvedTarget(view_of(agent))
        if parsed.kind == TARGET_DRAFT:
            if agent.draft_config is None:
                raise ValidationError("Agent has no draft to run")
            return ResolvedTarget(await self._overlay(agent, agent.draft_config))
        number = parsed.version or 0
        version = await self.version_repo.get_version(agent_id, number)
        if version is None:
            raise NotFoundError(f"Version {number} not found")
        return ResolvedTarget(await self._overlay(agent, version.config), number)

    async def _overlay(self, agent: Agent, cfg: dict) -> AgentView:
        org_id = agent.organization_id
        model_ref = None
        if "model_ref_id" in cfg:
            model_ref = await self.model_ref_repo.get_for_org(UUID(str(cfg["model_ref_id"])), org_id)
            if model_ref is None:
                raise ValidationError("The model of this config no longer exists")
        tools: list[Tool] = []
        if replaces_tools(cfg):
            tool_ids = [UUID(str(t)) for t in cfg.get("tool_ids", [])]
            found = await self.tool_repo.get_many_for_org(tool_ids, org_id)
            missing = set(tool_ids) - {t.id for t in found}
            if missing:
                raise ValidationError("A tool of this config no longer exists")
            tools = [*found]
            for raw in cfg.get("knowledge_base_ids", []):
                kb = await self.tool_repo.get_org_knowledge_base(UUID(str(raw)), org_id)
                if kb is None:
                    raise ValidationError("A knowledge base of this config no longer exists")
                stored = await self.tool_repo.get_by_name(f"{KB_TOOL_PREFIX}{kb.id}", org_id)
                tools.append(stored or kb_tool(kb.id, kb.name, org_id))
        return overlay_config(agent, cfg, model_ref=model_ref, tools=tools)
