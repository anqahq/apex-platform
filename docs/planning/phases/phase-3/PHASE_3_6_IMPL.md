# Phase 3.6 — Implementation Plan (Conversation retention policies)

**Spec:** `docs/planning/phases/PHASE_3_ENTERPRISE.md §3.6`
**Format:** agent-executor plan (dense). **Status:** Not started — best after 3.2 (audit log `delete_older_than` already exists).

> **Deletion is irreversible.** Default `enabled=False`; per-resource day counts required and `None`=keep forever; batched deletes only; every purge audited with counts. Guard the audit-log floor: reject `retain_audit_logs_days` below `RETENTION_AUDIT_FLOOR_DAYS`.

---

## Goal
A daily, idempotent, batched worker deletes each org's durable conversation history (`ChatEvent`), eval snapshots/scores, and audit logs older than that org's per-resource `RetentionPolicy` (default off, `None`=keep forever), purges stale Redis conversation-state keys, and audits every run — so enterprises can enforce data-retention/compliance limits.

## Codebase facts (verified — do not re-derive)
- `SavedConversation` is in `models/evaluation.py` (NOT `conversation.py`, which is an empty stub). `conversation.py` is irrelevant; ignore the old spec note.
- Durable chat history = **`ChatEvent`** (`models/chat_event.py`, table `chat_events`, has `organization_id` + `created_at`). Live chat state is Redis-only, key `apex:{principal}:conversation:{conversation_id}` (`storage/conversation_state.py::state_key`), already 1d TTL.
- `EvaluationScore` has **no** `organization_id` and **no** direct org FK — join via `run_id → EvaluationRun.organization_id`. Filter age on `EvaluationScore.created_at` (BaseModel gives it).
- `AuditLog`/`AuditLogRepository.delete_older_than(org_id, cutoff)` already exist (3.2). `created_at` uses `<` cutoff.
- `AuditLogger.log(...)` needs a `Request` → unusable in worker. Worker writes audit rows directly via `AuditLogRepository.create(...)` with system attribution (`user_id=None`, `user_email="system:retention"`).
- Enterprise pattern to mirror: `routes/orgs.py` (`require_enterprise` router-level dep, `app.state.redis` via `getattr`, `caller_org != org_id → 403`), `OrgQuotaRepository.upsert` (get-then-update/create), `models/org_quota.py` (UniqueConstraint per org).
- `BaseRepository[T]` (`repositories/base.py`) provides `create`/`update`/`get`. `OrgQuotaRepository` subclasses it.
- Eval worker (`worker.py`) loops `dequeue_evaluation_job(redis, timeout_seconds=30)` returning `None` on idle — the daily tick hooks the top of each loop iteration via a Redis timestamp guard.

---

## Execution groups

### Group 1 — Model + constants [PARALLEL]
1. `apex/src/apex/models/retention.py` — CREATE — `class RetentionPolicy(BaseModel)`, `__tablename__="retention_policies"`. Fields: `organization_id: Mapped[UUID]` = `mapped_column(PostgresUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)`; `retain_conversations_days: Mapped[int|None]` nullable; `retain_audit_logs_days: Mapped[int|None]` nullable; `retain_eval_scores_days: Mapped[int|None]` nullable; `enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)`. `__table_args__ = (UniqueConstraint("organization_id", name="uq_retention_policies_organization_id"),)`. Mirror imports from `models/org_quota.py`.
2. `apex/src/apex/core/config.py` — EDIT — add setting `retention_audit_floor_days: int = 30` (env `RETENTION_AUDIT_FLOOR_DAYS`). Constant used to reject too-aggressive audit-log retention.

### Group 2 — Persistence (requires: Group 1) [PARALLEL]
3. `apex/src/apex/models/__init__.py` — EDIT — import + export `RetentionPolicy` (match existing `OrgQuota` import line style).
4. `apex/src/apex/repositories/retention_repository.py` — CREATE — `class RetentionPolicyRepository(BaseRepository[RetentionPolicy])`; `__init__(self, session)` → `super().__init__(RetentionPolicy, session)`. Methods: `async def get_by_org(org_id: UUID) -> RetentionPolicy | None`; `async def list_enabled() -> list[RetentionPolicy]` (`select(RetentionPolicy).where(RetentionPolicy.enabled.is_(True))`); `async def upsert(org_id, *, retain_conversations_days, retain_audit_logs_days, retain_eval_scores_days, enabled) -> RetentionPolicy` (get-then-update/create, mirror `OrgQuotaRepository.upsert`).
5. `apex/src/apex/repositories/chat_event_repository.py` — EDIT — add `async def delete_older_than(self, org_id: UUID, cutoff: datetime, batch: int = 1000) -> int`. Batched loop: `delete(ChatEvent).where(ChatEvent.id.in_(select(ChatEvent.id).where(ChatEvent.organization_id==org_id, ChatEvent.created_at < cutoff).limit(batch)))`; sum `result.rowcount`; break when rowcount==0. Return total.
6. `apex/src/apex/repositories/evaluation_repository.py` — EDIT — in `SavedConversationRepository` add `async def delete_older_than(org_id, cutoff, batch=1000) -> int` (same batched pattern on `SavedConversation.organization_id`/`created_at`). In `EvaluationScoreRepository` add `async def delete_older_than(org_id, cutoff, batch=1000) -> int`: subquery selects `EvaluationScore.id` joined to `EvaluationRun` where `EvaluationRun.organization_id==org_id` AND `EvaluationScore.created_at < cutoff`, `.limit(batch)`; batched delete loop; return total. (`EvaluationScore` has no org column — join through `run_id`.)

Migration after 3–6: `cd apex && poetry run alembic revision --autogenerate -m "phase 3.6 retention_policies"` → verify only `retention_policies` table created (UNIQUE org, CASCADE FK) → `alembic upgrade head`.

### Group 3 — Worker (requires: Group 2) [SEQUENTIAL]
7. `apex/src/apex/retention_worker.py` — CREATE — `async def run_once(session: AsyncSession, redis: Redis) -> dict[UUID, dict]`. For each `policy` in `RetentionPolicyRepository(session).list_enabled()`: `now = datetime.now(timezone.utc)`, `counts: dict[str,int] = {}`. If `retain_conversations_days`: cutoff → `ChatEventRepository.delete_older_than` → `counts["chat_events"]`; `counts["redis_keys"] = await _purge_redis_conversations(redis, cutoff)`. If `retain_audit_logs_days`: `counts["audit_logs"] = await AuditLogRepository.delete_older_than(policy.organization_id, now - timedelta(days=retain_audit_logs_days))`. If `retain_eval_scores_days`: cutoff → `EvaluationScoreRepository.delete_older_than` (`counts["eval_scores"]`) and `SavedConversationRepository.delete_older_than` (`counts["saved_conversations"]`). Write audit row directly: `AuditLogRepository(session).create(organization_id=policy.organization_id, user_id=None, user_email="system:retention", action="retention.purged", resource_type="organization", resource_id=str(policy.organization_id), payload={"counts": counts})`. `await session.commit()` per policy (so one org's failure doesn't roll back others — wrap each policy in try/except, log+rollback on error, continue). Return `{org_id: counts}`.
8. `apex/src/apex/retention_worker.py` — EDIT (same file) — `async def _purge_redis_conversations(redis, cutoff) -> int`: `SCAN` (cursor loop, `match="apex:*:conversation:*"`, `count=500`) — NOT `KEYS`; for each key `GET`+JSON-decode, delete if `metadata.last_activity_at < cutoff.isoformat()`; tolerate decode errors (skip). Best-effort, global (key namespace is per-principal not per-org — cannot scope to one org; 1d TTL already expires most). Return deleted count.

### Group 4 — Schedule + API (requires: Group 3) [PARALLEL]
9. `apex/src/apex/worker.py` — EDIT — at top of `run_worker_loop` `while` body (before/after `dequeue`), call `await _maybe_run_retention(redis)`. New module-level `async def _maybe_run_retention(redis)`: Redis key `apex:retention:last_run` (ISO date string); if missing or value's date < today (UTC): open `AsyncSessionLocal()`, `await retention_worker.run_once(session, redis)`, then `redis.set("apex:retention:last_run", today_iso)`. Guard exceptions (log, don't crash the eval loop). DECISION: eval-worker tick chosen over dedicated service (retention volume low; reuses existing process/Redis).
10. `apex/src/apex/api/v1/routes/orgs.py` — EDIT — add `GET /orgs/retention` and `PUT /orgs/{org_id}/retention` (router already has `require_enterprise` + `/orgs` prefix). `RetentionResponse`/`RetentionUpdate` Pydantic models (fields = the three `*_days: Optional[int] = Field(None, ge=1)` + `enabled: bool`). PUT: `caller_org != org_id → 403`; if `body.retain_audit_logs_days is not None and body.retain_audit_logs_days < settings.retention_audit_floor_days → 400` "audit-log retention below compliance floor"; then `RetentionPolicyRepository(db).upsert(...)`; return current policy. GET: `get_by_org` for `caller_org`, return defaults (all `None`, `enabled=False`) if no row.

### Group 5 — Portal (requires: Group 4) [PARALLEL]
11. `portal/src/lib/api/retention.ts` — CREATE — mirror `lib/api/quota.ts`: `getRetention()` → `GET /orgs/retention`; `updateRetention(orgId, body)` → `PUT /orgs/${orgId}/retention`. Types `RetentionPolicy`, `RetentionUpdate`.
12. `portal/src/app/(dashboard)/settings/retention/page.tsx` — CREATE — mirror `settings/usage` page shape. Three number inputs (conversations / audit logs / eval scores days, blank=keep forever), `enabled` toggle, Save. Prominent destructive-action warning; confirm dialog before enabling. TanStack Query for load/save.

### Group 6 — Tests + docs (requires: Group 5) [PARALLEL]
13. `apex/tests/unit/services/test_retention_worker.py` — CREATE — see Test cases.
14. `apex/tests/integration/test_retention.py` — CREATE — see Test cases.
15. `docs/PROJECT_STATE.md` — EDIT — mark Phase 3.6 ✅ (one row). `docs/DECISIONS.md` — EDIT — append entry (REQUIRED, same commit): eval-worker daily tick vs dedicated process; batched IN-subquery deletes; audit-log floor guard; Redis purge is best-effort/global (key namespace not org-scoped, TTL covers most).

---

## New types / exceptions / constants
- `RetentionPolicy(BaseModel)` — `apex/src/apex/models/retention.py`; fields per step 1. Base `BaseModel` supplies `id`, `created_at`, `updated_at`.
- `settings.retention_audit_floor_days: int = 30` — `core/config.py`.
- Redis keys: `apex:retention:last_run` (ISO date, idempotency guard). Conversation scan match `apex:*:conversation:*`.
- Pydantic (`routes/orgs.py`): `RetentionResponse{retain_conversations_days, retain_audit_logs_days, retain_eval_scores_days: Optional[int]; enabled: bool}`; `RetentionUpdate` same with `Field(None, ge=1)` on day fields.
- Audit action constant: `"retention.purged"`, `resource_type="organization"`, `payload={"counts": {...}}`.

## Insertion points for large file edits
- `apex/src/apex/worker.py` (>100 lines): insert `_maybe_run_retention` as a new module-level async def above `run_worker_loop`; inside `run_worker_loop`, insert the `await _maybe_run_retention(redis)` call as the **first statement inside** `while not _shutdown:` (before `run_id = await dequeue_evaluation_job(...)`).
- `apex/src/apex/api/v1/routes/orgs.py` (≈90 lines): append the two retention models after `QuotaUpdate`, and the two endpoints after `set_org_quota`.
- `apex/src/apex/repositories/evaluation_repository.py`: add methods inside the existing `EvaluationScoreRepository` and `SavedConversationRepository` classes (do not create new classes).

## Test cases (one line each)
- `test_retention_worker.py::test_deletes_only_older_than_cutoff` — fakeredis+mocked repos: repo `delete_older_than` called with cutoff = now − retain_days. [UNIT]
- `test_retention_worker.py::test_none_field_skipped` — `retain_eval_scores_days=None` → eval-score repo never called. [UNIT]
- `test_retention_worker.py::test_disabled_org_skipped` — `list_enabled` excludes `enabled=False`; `run_once` no-ops. [UNIT]
- `test_retention_worker.py::test_audit_row_written_with_counts` — `AuditLogRepository.create` called once per org, action `retention.purged`, payload counts. [UNIT]
- `test_retention_worker.py::test_redis_scan_not_keys` — uses SCAN cursor loop; deletes only keys whose `last_activity_at < cutoff`. [UNIT]
- `test_retention_worker.py::test_one_org_failure_isolated` — exception purging org A still processes org B (per-policy try/except). [UNIT]
- `test_retention.py::test_old_chat_events_deleted_new_kept` — seed old+new `ChatEvent`; run; only old gone. [INTEGRATION]
- `test_retention.py::test_eval_scores_join_org` — scores under org A run deleted, org B untouched (join via EvaluationRun). [INTEGRATION]
- `test_retention.py::test_idempotent_second_run` — second `run_once` deletes 0. [INTEGRATION]
- `test_retention.py::test_audit_floor_rejected` — `PUT` with `retain_audit_logs_days < floor` → 400. [INTEGRATION]
- `test_retention.py::test_org_isolation` — org A policy never deletes org B rows in any table. [INTEGRATION]

## Completion signal
- `GET /orgs/retention` returns 200 with the four fields (defaults `null`/`false` when no row).
- `PUT /orgs/{org_id}/retention` with `retain_audit_logs_days` below floor → 400; mismatched org → 403.
- `retention_policies` table exists with UNIQUE(organization_id) and CASCADE FK; migration applied.
- After a daily tick, `ChatEvent`/`SavedConversation`/`EvaluationScore`/`AuditLog` rows older than each enabled org's per-resource cutoff are gone; a second tick same day deletes nothing (`apex:retention:last_run` guard).
- Each purge writes one `audit_logs` row `action=retention.purged` with per-table counts in `payload`.
- Redis conversation-state keys older than cutoff removed via SCAN (no `KEYS` call in code).
- `enabled=False` orgs and `None` fields are never touched.
- `docs/DECISIONS.md` has the 3.6 entry; `docs/PROJECT_STATE.md` shows 3.6 ✅.

## Constraints
- No comments unless WHY is non-obvious.
- No error handling for internal/impossible paths (do guard per-org worker failures + Redis-down in tick).
- No helpers for one-time ops.
- No backwards-compat shims.
- Batched deletes only (IN-subquery + LIMIT loop) — never an unbounded mass `DELETE`.
- `SCAN` not `KEYS`.
- DECISIONS.md entry required in the same commit (commit-msg hook enforces; touches apex/ + portal/).

## Files touched — quick reference
| File | Action |
|------|--------|
| `apex/src/apex/models/retention.py` | New — `RetentionPolicy` |
| `apex/src/apex/models/__init__.py` | Import/export |
| `apex/src/apex/core/config.py` | `retention_audit_floor_days` |
| `apex/src/apex/repositories/retention_repository.py` | New |
| `apex/src/apex/repositories/chat_event_repository.py` | `delete_older_than` |
| `apex/src/apex/repositories/evaluation_repository.py` | `delete_older_than` on Score + SavedConversation repos |
| `apex/src/apex/retention_worker.py` | New — `run_once` + `_purge_redis_conversations` |
| `apex/src/apex/worker.py` | `_maybe_run_retention` daily tick |
| `apex/src/apex/api/v1/routes/orgs.py` | `GET/PUT /orgs(/{id})/retention` |
| `portal/src/lib/api/retention.ts` | New |
| `portal/src/app/(dashboard)/settings/retention/page.tsx` | New |
| `apex/tests/unit/services/test_retention_worker.py` | New |
| `apex/tests/integration/test_retention.py` | New |
| `alembic/versions/` | Migration (retention_policies) |
| `docs/PROJECT_STATE.md`, `docs/DECISIONS.md` | Status + decision |
