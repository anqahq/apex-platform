# Phase 3.7 — Implementation Plan (Agent versioning & rollback)

**Spec:** `docs/planning/phases/PHASE_3_ENTERPRISE.md §3.7`
**Status:** Not started
**Executor:** AI agent. Format is dependency-ordered execution groups, not prose.

---

## Goal
On every agent edit/restore, snapshot the *pre-edit* agent config into an immutable, self-contained `AgentVersion` (JSONB) so any prior state can be listed, diffed, and restored; restore re-applies a snapshot (scalars + tool re-sync) and is itself recorded as a new version.

---

## Execution groups

### Group 1 — Model + migration [SEQUENTIAL]
1. `apex/src/apex/models/agent_version.py` — CREATE — `AgentVersion(BaseModel)`, `__tablename__="agent_versions"`. Fields: `agent_id: Mapped[UUID]` FK `agents.id` `ondelete="CASCADE"` indexed nullable=False; `version_number: Mapped[int]` nullable=False; `created_by_user_id: Mapped[Optional[UUID]]` FK `users.id` `ondelete="SET NULL"` nullable=True; `config: Mapped[dict]` `mapped_column(JSON, nullable=False)`; `note: Mapped[Optional[str]]` `mapped_column(Text, nullable=True)`. Add `__table_args__ = (UniqueConstraint("agent_id", "version_number", name="uq_agent_version_number"),)`. No relationship needed on `Agent` (query by `agent_id`). Use `PostgresUUID(as_uuid=True)` like `agent.py`.
2. `apex/src/apex/models/__init__.py` — EDIT — add `from apex.models.agent_version import AgentVersion` and `"AgentVersion"` to `__all__` (mirror line 24 / line 53 RetentionPolicy pattern).
3. `apex/migrations/versions/<rev>_phase_3_7_agent_versions.py` — CREATE via `poetry run alembic revision --autogenerate -m "phase 3.7 agent versions"`. Verify: `create_table` agent_versions with `id/created_at/updated_at` (BaseModel), FKs with stated `ondelete`, unique `(agent_id, version_number)`, index on `agent_id`. down_revision = current head (`fbe1ce11aa48` or whatever `alembic heads` reports — confirm, do not hardcode). If multiple heads, autogenerate a merge first.

### Group 2 — Repository (requires: Group 1) [SEQUENTIAL]
4. `apex/src/apex/repositories/agent_version_repository.py` — CREATE — `AgentVersionRepository(BaseRepository[AgentVersion])`, `__init__(self, session)` → `super().__init__(AgentVersion, session)`. Methods below (signatures in "New types"). `next_version_number` uses `select(func.coalesce(func.max(AgentVersion.version_number), 0)).where(agent_id==).with_for_update()` then `+1`. `list_for_agent` orders `version_number.desc()`. `get` filters `agent_id` AND `version_number`.

### Group 3 — Service (requires: Group 2) [SEQUENTIAL]
5. `apex/src/apex/services/agent_service.py` — EDIT `__init__` — add param `version_repo: "AgentVersionRepository" = None` and store `self.version_repo = version_repo`. Import `AgentVersionRepository` at top.
6. `apex/src/apex/services/agent_service.py` — EDIT — add `_snapshot_config(self, agent: Agent) -> dict`: returns `{"system_message": agent.system_message, "model_ref_id": str(agent.model_ref_id), "tool_ids": [...], "knowledge_base_ids": [...], "guardrail_config": agent.guardrail_config, "pii_config": agent.pii_config, "max_iterations": agent.max_iterations, "temperature": agent.temperature, "max_tokens": agent.max_tokens, "config": agent.config}`. Derive `tool_ids` and `knowledge_base_ids` from `await self.agent_tool_repo.get_by_agent(agent_id)` (split kb-rag tools → `knowledge_base_ids`, others → `tool_ids`), matching `_agent_to_response` logic in `agents.py:82-95`. Serialize UUIDs to `str` (JSONB-safe).
7. `apex/src/apex/services/agent_service.py` — EDIT `update_agent` — at top, after the `agent.organization_id != organization_id` guard (line ~223) and BEFORE building `update_data`: `snapshot = await self._snapshot_config(agent); await self.version_repo.create(agent_id=agent_id, version_number=await self.version_repo.next_version_number(agent_id), config=snapshot, created_by_user_id=user_id, note=None)`. Add `user_id: Optional[UUID] = None` param to `update_agent` signature.
8. `apex/src/apex/services/agent_service.py` — EDIT `create_agent` — after tools+KB attached, before `return agent`: create v1 snapshot (`note="initial"`). Add `user_id: Optional[UUID] = None` param. (Recommended per spec — origin state.)
9. `apex/src/apex/services/agent_service.py` — EDIT — add `restore_version(self, agent_id, organization_id, version_number, user_id) -> Optional[Agent]` and `list_versions` / `get_version` passthroughs. `restore_version`: org-guard agent; `target = await self.version_repo.get(agent_id, version_number)` (None→return None); snapshot current first with `note=f"before restore to v{version_number}"`; apply `target.config` via existing repo update + tool re-sync (reuse `update_agent` tool/KB deletion+re-add block, or call `update_agent` with fields from config). Return `await self.agent_repo.get_with_tools(agent_id)`.

### Group 4 — Endpoints (requires: Group 3) [SEQUENTIAL]
10. `apex/src/apex/api/v1/routes/agents.py` — EDIT `get_agent_service` — pass `version_repo=AgentVersionRepository(db)`. Import `AgentVersionRepository`. Import `require_enterprise` from `apex.api.dependencies`.
11. `apex/src/apex/api/v1/routes/agents.py` — EDIT `update_agent` route — pass `user_id=UUID(user_data["sub"])` into `update_kwargs` (guard empty `sub` → None for api-key callers without user).
12. `apex/src/apex/api/v1/routes/agents.py` — EDIT — add 3 routes, each `dependencies=[Depends(require_enterprise)]`, org-scoped via `user_data.get("org_id")`:
    - `GET /agents/{agent_id}/versions` → `list_versions` → `list[AgentVersionResponse]`, newest first; 404 if agent not in org.
    - `GET /agents/{agent_id}/versions/{version_number}` → `get_version` → `AgentVersionResponse`; 404 if missing.
    - `POST /agents/{agent_id}/versions/{version_number}/restore` → `restore_version(..., user_id=UUID(user_data["sub"]))` → `AgentResponse` via `_agent_to_response`; 404 if agent/version missing. Audit-log `Action.AGENT_UPDATED` with payload `{"restored_from": version_number}`.
13. `apex/src/apex/api/v1/schemas/agents.py` — EDIT — add `AgentVersionResponse` Pydantic schema (fields in "New types").

### Group 5 — Portal (requires: Group 4) [PARALLEL]
14. `portal/src/lib/api/agents.ts` — EDIT — add `listVersions(agentId)`, `getVersion(agentId, n)`, `restoreVersion(agentId, n)` calling the 3 endpoints; add `AgentVersion` TS type.
15. `portal/src/app/(dashboard)/agents/[id]/` (agent detail/editor component) — EDIT — add `"use client"` version-history drawer: list (version_number, created_at, author, note), select-two diff (system_message text diff + tool/KB/model changed indicators), "Restore" button → confirm dialog → `restoreVersion` → invalidate agent query. Use TanStack Query + existing shadcn drawer/dialog primitives.

### Group 6 — Tests + docs (requires: Group 3/4) [PARALLEL]
16. `apex/tests/unit/services/test_agent_versioning.py` — CREATE — see Test cases.
17. `apex/tests/integration/api/test_agent_versions.py` — CREATE — see Test cases.
18. `docs/PROJECT_STATE.md` — EDIT — Phase 3.7 → ✅ with one-line summary.
19. `docs/DECISIONS.md` — EDIT — append entry (what+why+rejected alt): snapshot-before-edit; self-contained JSONB config blob (immune to schema drift / deleted tools); restore-as-new-version; per-agent monotonic `version_number` via row-locked MAX+1. **Same commit (commit-msg hook enforces).**

---

## New types / exceptions / constants

`apex/src/apex/models/agent_version.py`:
```python
class AgentVersion(BaseModel):
    __tablename__ = "agent_versions"
    agent_id: Mapped[UUID]              # FK agents.id ondelete=CASCADE, index, NN
    version_number: Mapped[int]         # per-agent, NN
    created_by_user_id: Mapped[Optional[UUID]]  # FK users.id ondelete=SET NULL, nullable
    config: Mapped[dict]                # JSON, NN — self-contained snapshot
    note: Mapped[Optional[str]]         # Text, nullable
    __table_args__ = (UniqueConstraint("agent_id", "version_number", name="uq_agent_version_number"),)
```

`AgentVersionRepository` methods:
```python
async def next_version_number(self, agent_id: UUID) -> int        # row-locked MAX+1
async def create(self, *, agent_id, version_number, config, created_by_user_id, note=None) -> AgentVersion
async def list_for_agent(self, agent_id: UUID) -> list[AgentVersion]   # version_number desc
async def get(self, agent_id: UUID, version_number: int) -> AgentVersion | None
```

`AgentVersionResponse` (schemas/agents.py):
```python
id: UUID
agent_id: UUID
version_number: int
created_by_user_id: UUID | None
config: dict
note: str | None
created_at: str   # isoformat
```

config blob shape (JSONB, all UUIDs as str):
`{system_message, model_ref_id, tool_ids[], knowledge_base_ids[], guardrail_config, pii_config, max_iterations, temperature, max_tokens, config}`

---

## Insertion points for large file edits

- `agent_service.py` `update_agent` (>100 line file): insert snapshot block AFTER `if not agent or agent.organization_id != organization_id: return None` (line ~222-223), BEFORE `if model_ref_id is not None:` (line 225). Reuse the existing tool-replace block (lines 276-285) + KB-resync block (287-296) for `restore_version`'s tool re-sync — extract to a private `_apply_tool_ids` / `_sync_kb_tools` reuse rather than duplicating.
- `agents.py` `get_agent_service` (line 34-41): add `version_repo=AgentVersionRepository(db)` as a 5th arg.
- `agents.py`: insert 3 new routes AFTER `update_agent` route (ends line 379), BEFORE `delete_agent` (line 382).

---

## Test cases (one line each)
- `test_agent_versioning.py::test_update_creates_pre_edit_snapshot` — PATCH records a version holding the OLD system_message, not the new. [UNIT]
- `test_agent_versioning.py::test_version_number_increments_per_agent` — two agents each start at their own v1/v2; numbers independent. [UNIT]
- `test_agent_versioning.py::test_restore_snapshots_current_then_applies_target` — restore creates a new version (note "before restore…") then agent fields == target.config. [UNIT]
- `test_agent_versioning.py::test_restore_resyncs_tools` — restore deletes current AgentTool rows and recreates from config["tool_ids"]. [UNIT]
- `test_agent_versioning.py::test_create_agent_writes_v1` — create_agent yields one version note="initial". [UNIT]
- `test_agent_versions.py::test_edit_then_version_listed` — PATCH → GET /versions returns the pre-edit snapshot newest-first. [INTEGRATION]
- `test_agent_versions.py::test_restore_brings_back_prompt_and_tools` — restore endpoint returns agent with old prompt+tools. [INTEGRATION]
- `test_agent_versions.py::test_restore_recorded_as_new_version` — after restore, /versions count increased and new row references prior state. [INTEGRATION]
- `test_agent_versions.py::test_versions_org_isolation` — other org gets 404 on /versions and /restore. [INTEGRATION]
- `test_agent_versions.py::test_versions_require_enterprise` — non-enterprise org → 403. [INTEGRATION]

---

## Completion signal
- `agent_versions` table exists with unique `(agent_id, version_number)` and `agent_id` index; migration applies cleanly on current head.
- Every `PATCH /agents/{id}` writes one `AgentVersion` holding the pre-edit config before the patch is applied.
- `GET /agents/{id}/versions` returns 200, newest-first; `GET .../versions/{n}` returns the snapshot; both 404 cross-org.
- `POST /agents/{id}/versions/{n}/restore` returns 200 AgentResponse with target system_message + re-synced tools/KB/model, AND creates a new version row (note "before restore to v{n}").
- `version_number` is per-agent monotonic with no duplicate under concurrent edits (row-locked MAX+1).
- Enterprise-gated: non-enterprise caller → 403 on all 3 routes.
- Portal drawer lists versions, diffs two, restores with confirm + refetch.
- `docs/PROJECT_STATE.md` Phase 3.7 ✅ and `docs/DECISIONS.md` entry present in the same commit.

---

## Constraints
- No comments unless WHY is non-obvious (per CLAUDE.md rule 7 — don't add to untouched code).
- No error handling for impossible internal paths; only the 404/403/400 user-facing cases above.
- No one-off helpers; reuse `update_agent`'s tool/KB sync blocks for restore.
- Versions are immutable — never UPDATE/DELETE an `agent_versions` row.
- Async-first; SQL only in `agent_version_repository.py`; no LLM calls.
- DECISIONS.md entry required in the same commit (commit-msg hook blocks otherwise).
