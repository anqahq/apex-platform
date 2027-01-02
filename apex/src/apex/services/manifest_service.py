"""Apply an `apex.yaml` manifest to an organization and export an agent back to one."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import ValidationError as SchemaError

from apex.core.exceptions import ConflictError, NotFoundError, UnprocessableError, ValidationError
from apex.manifest import (
    Lookup,
    Manifest,
    ManifestJudge,
    ManifestSuite,
    agent_to_manifest,
    case_to_messages,
    manifest_to_config,
    messages_to_case,
)
from apex.manifest.schema import MANIFEST_VERSION
from apex.ml.evaluation.judge import DEFAULT_JUDGE_PROMPT_TEMPLATE
from apex.models.agent import Agent
from apex.repositories.agent_repository import AgentRepository
from apex.repositories.evaluation_repository import (
    EvaluationJudgeConfigRepository,
    SavedConversationRepository,
    TestSuiteRepository,
)
from apex.repositories.model_ref_repository import ModelRefRepository
from apex.repositories.tool_repository import ToolRepository
from apex.services.agent_service import AgentService

ApplyMode = Literal["draft", "ship", "create"]
NIL_USER = UUID(int=0)
SHIP_NOTE = "applied manifest"


@dataclass(frozen=True)
class ApplyResult:
    agent_id: UUID
    mode: ApplyMode
    created: bool
    draft: bool
    shipped: bool
    judge_id: UUID | None
    suite_ids: list[UUID]


def made_by_manifest(saved: Any) -> bool:
    """A manifest case holds user turns (plus the assistant turn marked `reference`); a transcript
    saved from a chat has unmarked assistant turns and is never overwritten."""
    return all(m.get("role") == "user" or m.get("reference") is True for m in saved.messages or [])


def _bad_text(text: str, where: str) -> str | None:
    if "\x00" in text:
        return f"{where} contains a NUL character"
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return f"{where} contains a lone surrogate (not valid text)"
    return None


def unstorable(value: Any, where: str) -> str | None:
    """Where `value` holds what the database cannot store as JSON (a NUL in a string, a date, a set...), else None."""
    if isinstance(value, str):
        return _bad_text(value, where)
    if isinstance(value, float):
        return None if math.isfinite(value) else f"{where} is NaN or infinite"
    if value is None or isinstance(value, (bool, int)):
        return None
    if isinstance(value, list):
        children = ((f"{where}[{i}]", v) for i, v in enumerate(value))
    elif isinstance(value, dict):
        children = ((f"{where}.{k}", v) for k, v in value.items())
        if bad := next((k for k in value if not isinstance(k, str) or _bad_text(k, where)), None):
            return f"{where}: key {bad!r} must be a plain string"
    else:
        return f"{where} holds a {type(value).__name__}; only strings, numbers, booleans, lists and maps are allowed (quote it)"
    return next((msg for path, v in children if (msg := unstorable(v, path))), None)


def _first_by_name(items: list[Any]) -> dict[str, UUID]:
    """name -> id; the oldest item wins when names repeat."""
    return {item.name: item.id for item in reversed(items)}


class ManifestService:
    def __init__(
        self,
        agents: AgentService,
        agent_repo: AgentRepository,
        tool_repo: ToolRepository,
        model_ref_repo: ModelRefRepository,
        judge_repo: EvaluationJudgeConfigRepository,
        saved_repo: SavedConversationRepository,
        suite_repo: TestSuiteRepository,
    ) -> None:
        self.agents = agents
        self.agent_repo = agent_repo
        self.tool_repo = tool_repo
        self.model_ref_repo = model_ref_repo
        self.judge_repo = judge_repo
        self.saved_repo = saved_repo
        self.suite_repo = suite_repo

    async def _catalog(self, org_id: UUID) -> tuple[list[Any], list[Any], list[Any]]:
        """(model refs, tools, knowledge bases) of the org."""
        return (
            await self.model_ref_repo.list_all_for_org(org_id),
            await self.tool_repo.list_for_org(org_id),
            await self.tool_repo.list_knowledge_bases(org_id),
        )

    async def _lookup(self, org_id: UUID) -> Lookup:
        models, tools, knowledge = await self._catalog(org_id)
        return Lookup(
            models=_first_by_name(models), tools=_first_by_name(tools), knowledge=_first_by_name(knowledge)
        )

    async def _default_model_ref(self, org_id: UUID) -> UUID:
        default = await self.agent_repo.get_default(org_id)
        if default is None:
            raise ValidationError("agent.model is required: the organization has no agent to take a default from")
        return default.model_ref_id

    async def preflight_create(self, org_id: UUID, manifest: Manifest, new_knowledge: set[str]) -> None:
        """Raise what `apply(mode="create")` would raise, before anything is written.

        `new_knowledge`: names of knowledge bases the caller is about to create."""
        if problem := unstorable(manifest.model_dump(), "apex.yaml"):
            raise UnprocessableError(problem)
        if await self.agent_repo.get_by_name(org_id, manifest.agent.name) is not None:
            raise ConflictError(f"Agent {manifest.agent.name!r} already exists")
        if manifest.judge and await self.judge_repo.get_by_name(org_id, manifest.judge.name) is not None:
            raise ConflictError(f"Judge config {manifest.judge.name!r} already exists")
        lookup = await self._lookup(org_id)
        planned = replace(lookup, knowledge={**lookup.knowledge, **{n: uuid4() for n in new_knowledge}})
        resolved = manifest_to_config(manifest, planned)
        if resolved.errors:
            raise UnprocessableError("; ".join(resolved.errors))
        if "model_ref_id" not in resolved.config:
            await self._default_model_ref(org_id)

    async def _create_agent(self, org_id: UUID, user_id: UUID | None, manifest: Manifest, config: dict) -> Agent:
        model_ref_id = UUID(config["model_ref_id"]) if "model_ref_id" in config else await self._default_model_ref(org_id)
        agent = await self.agents.create_agent(
            name=manifest.agent.name,
            organization_id=org_id,
            model_ref_id=model_ref_id,
            system_message=config.get("system_message"),
            temperature=config.get("temperature"),
            max_tokens=config.get("max_tokens"),
            tool_ids=[UUID(t) for t in config.get("tool_ids", [])],
            knowledge_base_ids=[UUID(k) for k in config.get("knowledge_base_ids", [])],
            user_id=user_id,
        )
        if "guardrail_config" in config:
            await self.agents.update_agent(
                agent.id, org_id, guardrail_config=config["guardrail_config"], user_id=user_id
            )
        return agent

    async def _write_agent(
        self, org_id: UUID, user_id: UUID | None, manifest: Manifest, config: dict, mode: ApplyMode
    ) -> tuple[Agent, bool, bool, bool]:
        """(agent, created, draft_written, shipped)."""
        existing = await self.agent_repo.get_by_name(org_id, manifest.agent.name)
        if mode == "create" and existing is not None:
            raise ConflictError(f"Agent {manifest.agent.name!r} already exists; use mode draft or ship")
        if existing is None:
            created = await self._create_agent(org_id, user_id, manifest, config)
            if mode == "draft":
                await self.agents.put_draft(created.id, org_id, config)
            return created, True, mode == "draft", False
        await self.agents.put_draft(existing.id, org_id, config)
        if mode == "draft":
            return existing, False, True, False
        shipped = await self.agents.ship_draft(existing.id, org_id, user_id, note=SHIP_NOTE)
        return shipped or existing, False, False, shipped is not None

    async def _upsert_judge(self, org_id: UUID, judge: ManifestJudge, model_ref_id: UUID) -> UUID:
        existing = await self.judge_repo.get_by_name(org_id, judge.name)
        changes = {
            k: v
            for k, v in (("rubric", judge.rubric), ("prompt_template", judge.prompt_template))
            if v is not None
        }
        if existing is not None:
            if changes:
                await self.judge_repo.update(existing.id, **changes)
            return existing.id
        created = await self.judge_repo.create(
            name=judge.name,
            organization_id=org_id,
            model_ref_id=model_ref_id,
            **{"prompt_template": DEFAULT_JUDGE_PROMPT_TEMPLATE, **changes},
        )
        return created.id

    async def _upsert_suite(
        self, org_id: UUID, user_id: UUID | None, agent_id: UUID, suite: ManifestSuite
    ) -> UUID:
        existing = next(
            (s for s in await self.suite_repo.list_for_agent(org_id, agent_id) if s.name == suite.name),
            None,
        )
        current = await self.saved_repo.get_many_for_org(
            [UUID(str(i)) for i in (existing.saved_conversation_ids if existing else [])], org_id
        )
        by_label = {s.label: s for s in current if made_by_manifest(s)}
        case_ids: list[str] = []
        for case in suite.cases:
            messages = case_to_messages(case)
            saved = by_label.get(case.name)
            if saved is not None:
                await self.saved_repo.update(saved.id, messages=messages)
                case_ids.append(str(saved.id))
                continue
            created = await self.saved_repo.create(
                organization_id=org_id,
                conversation_id=uuid4(),
                user_id=user_id or NIL_USER,
                label=case.name,
                agent_id=agent_id,
                messages=messages,
            )
            case_ids.append(str(created.id))
        fields = {"saved_conversation_ids": case_ids, "run_on_change": suite.run_on_change}
        if existing is not None:
            await self.suite_repo.update(existing.id, **fields)
            return existing.id
        created_suite = await self.suite_repo.create(
            name=suite.name, organization_id=org_id, agent_id=agent_id, **fields
        )
        return created_suite.id

    async def apply(
        self, org_id: UUID, user_id: UUID | None, manifest: Manifest, mode: ApplyMode
    ) -> ApplyResult:
        """Write the agent (draft, ship or create) and upsert its judge and suites.

        ``mode=draft`` only defers the agent config: the judge rubric and the suites (cases,
        ``run_on_change``) are updated live. Cases overwrite only conversations a manifest made
        (user turns only); a same-named transcript saved from a chat is left alone and a new
        conversation is created.
        """
        resolved = manifest_to_config(manifest, await self._lookup(org_id))
        if resolved.errors:
            raise UnprocessableError("; ".join(resolved.errors))
        try:
            agent, created, draft, shipped = await self._write_agent(
                org_id, user_id, manifest, resolved.config, mode
            )
        except ValueError as e:
            raise UnprocessableError(str(e))
        judge_id = (
            await self._upsert_judge(
                org_id,
                manifest.judge,
                UUID(resolved.config["model_ref_id"]) if "model_ref_id" in resolved.config else agent.model_ref_id,
            )
            if manifest.judge
            else None
        )
        suite_ids = [await self._upsert_suite(org_id, user_id, agent.id, s) for s in manifest.suites]
        return ApplyResult(agent.id, mode, created, draft, shipped, judge_id, suite_ids)

    async def export(
        self, org_id: UUID, agent_id: UUID, *, draft: bool = False, judge_name: str | None = None
    ) -> Manifest:
        agent = await self.agent_repo.get(agent_id)
        if agent is None or agent.organization_id != org_id:
            raise NotFoundError(f"Agent {agent_id} not found")
        config = (agent.draft_config if draft else None) or await self.agents.get_live_config(agent_id, org_id)
        if config is None:
            raise NotFoundError(f"Agent {agent_id} not found")
        # id -> name straight from the rows: inverting name -> id drops a model that shares its name
        by_id = tuple({str(item.id): item.name for item in items} for items in await self._catalog(org_id))
        judge = await self._export_judge(org_id, judge_name or await self._only_judge_name(org_id))
        suites = [await self._export_suite(org_id, s) for s in await self.suite_repo.list_for_agent(org_id, agent_id)]
        try:
            return Manifest(
                version=MANIFEST_VERSION,
                agent=agent_to_manifest(agent.name, config, *by_id),
                judge=judge,
                suites=suites,
            )
        except SchemaError as e:
            raise UnprocessableError(
                "This agent cannot be exported as a manifest: "
                + "; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors())
            ) from e

    async def _only_judge_name(self, org_id: UUID) -> str | None:
        """The org's judge when it has exactly one (no judge is linked to an agent), else None."""
        judges = await self.judge_repo.get_by_organization(organization_id=org_id, skip=0, limit=2)
        return judges[0].name if len(judges) == 1 else None

    async def _export_judge(self, org_id: UUID, name: str | None) -> ManifestJudge | None:
        if name is None:
            return None
        judge = await self.judge_repo.get_by_name(org_id, name)
        if judge is None:
            raise NotFoundError(f"Judge config {name!r} not found")
        return ManifestJudge(name=judge.name, rubric=judge.rubric, prompt_template=judge.prompt_template)

    async def _export_suite(self, org_id: UUID, suite: Any) -> ManifestSuite:
        saved = await self.saved_repo.get_many_for_org(
            [UUID(str(i)) for i in suite.saved_conversation_ids or []], org_id
        )
        cases = [messages_to_case(s.label, s.messages) for s in saved]
        try:
            return ManifestSuite(
                name=suite.name, run_on_change=suite.run_on_change, cases=[c for c in cases if c]
            )
        except SchemaError as e:
            raise UnprocessableError(
                f"Suite {suite.name!r} cannot be exported: "
                + "; ".join(err["msg"] for err in e.errors())
            ) from e
