# Phase 3.2 — Implementation Plan (Audit logs)

**Spec:** `docs/planning/phases/PHASE_3_ENTERPRISE.md §3.2`
**Status:** Not started — **ship second** (compliance / SOC 2 prerequisite)
**Prerequisite reading:** `docs/PROJECT_STATE.md`, `CLAUDE.md`, the route layer
(`apex/src/apex/api/v1/routes/`), `apex/src/apex/api/dependencies.py` (principal/request
access), and the webhook service for the existing "fire-and-forget after mutation"
pattern (`apex/src/apex/services/webhook_service.py`).

> **Append-only, write-after-success, never block the request.** An audit row records
> *who / what / on what / from where / when*. It is written **after** a successful
> mutation and **before** the response returns, but a logging failure must never fail
> the user's action — log-and-continue. The table is append-only: no update, no
> soft-delete. Retention is handled centrally by Phase 3.6, not here.

---

## Architecture at a glance

```
Route handler
  └─ service.mutate(...)            # the real work
  └─ await audit.log(              # after success, before return
        action="agent.created",
        resource_type="agent", resource_id=agent.id,
        payload={"after": {...}},   # before+after for updates
        request=request)            # ip + user_agent + principal pulled from here
  └─ return result

GET /audit-logs  → AuditLogRepository (filter: user/action/resource/date, paginated)
                 → enterprise-only, org-admin
```

`audit.log` is `async` and self-contained (own DB write); wrap its call site so an
exception is logged and swallowed — the mutation already committed.

---

## Dependency order

```
A. AuditLog model + migration (append-only)        (no deps)
B. AuditLogRepository (insert + filtered query)     (needs A)
C. AuditLogger service (log(...), request-aware)    (needs B)
D. Wire AuditLogger into mutating routes            (needs C)
E. GET /audit-logs endpoint (filter/paginate)       (needs B)
F. Portal audit-log viewer + CSV export             (needs E)
G. Tests                                            (alongside)
```

---

## A — `AuditLog` model + migration

**File:** `apex/src/apex/models/audit_log.py` *(new)*

```python
class AuditLog(BaseModel):
    __tablename__ = "audit_logs"

    organization_id: Mapped[UUID]       # FK organizations.id ON DELETE CASCADE, indexed
    user_id: Mapped[UUID | None]        # FK users.id ON DELETE SET NULL (keep log if user removed)
    user_email: Mapped[str]             # snapshot — survives user deletion
    action: Mapped[str]                 # "agent.created", "document.deleted", ... indexed
    resource_type: Mapped[str]          # "agent" | "document" | ... indexed
    resource_id: Mapped[str | None]     # str(uuid) of the affected resource
    ip_address: Mapped[str | None]
    user_agent: Mapped[str | None]
    payload: Mapped[dict | None]        # JSONB — {"before": {...}, "after": {...}} for updates
    # created_at comes from BaseModel
```

- No `updated_at`/soft-delete — append-only.
- Composite index `(organization_id, created_at desc)` for the default viewer query;
  add indexes on `action` and `resource_type` for filters.
- `user_id` is `SET NULL` on user delete but `user_email` snapshot stays — the audit
  trail must outlive the actor.

**Checklist:**
- [ ] `models/audit_log.py`; import in `models/__init__.py`.
- [ ] Migration; indexes on `(org_id, created_at)`, `action`, `resource_type`.

---

## B — `AuditLogRepository`

**File:** `apex/src/apex/repositories/audit_log_repository.py` *(new)*

```python
class AuditLogRepository(BaseRepository[AuditLog]):
    async def create(self, **fields) -> AuditLog
    async def query(self, org_id, *, user_id=None, action=None, resource_type=None,
                    start=None, end=None, limit=50, offset=0) -> tuple[list[AuditLog], int]
    async def delete_older_than(self, org_id, cutoff: datetime) -> int   # used by 3.6
```

`query` returns `(rows, total)` for pagination. `delete_older_than` is the only delete
and exists solely for the retention worker (3.6).

**Checklist:**
- [ ] Repo with filtered `query` (returns total) + `delete_older_than`.

---

## C — `AuditLogger` service

**File:** `apex/src/apex/services/audit_logger.py` *(new)*

```python
class AuditLogger:
    def __init__(self, repo: AuditLogRepository): ...

    async def log(self, *, action, resource_type, resource_id=None,
                  payload=None, principal: dict, request: Request) -> None:
        try:
            await self.repo.create(
                organization_id=UUID(principal["org_id"]),
                user_id=_uuid_or_none(principal.get("sub")),
                user_email=principal.get("email", "unknown"),
                action=action, resource_type=resource_type,
                resource_id=str(resource_id) if resource_id else None,
                ip_address=_client_ip(request),     # X-Forwarded-For aware
                user_agent=request.headers.get("user-agent"),
                payload=payload,
            )
        except Exception:
            logger.exception("audit log write failed for %s", action)  # never propagate
```

- `_client_ip` must honour `X-Forwarded-For` (Apex runs behind a proxy in deployment).
- Expose as a FastAPI dependency `get_audit_logger(session)` so routes inject it.
- For **API-key principals** there is no user — set `user_id=None`,
  `user_email=f"apikey:{key_id}"` so machine actions are still attributable.

**Checklist:**
- [ ] `AuditLogger.log(...)` — swallows its own errors, proxy-aware IP.
- [ ] `get_audit_logger` dependency.

---

## D — Wire into mutating routes

Add an `audit.log(...)` call after each successful mutation in the routes covering the
spec's action matrix. **Build/update of `payload`** should carry `before`/`after` for
updates (capture `before` prior to applying the patch).

| Resource | Route file | Actions |
|----------|-----------|---------|
| Agent | `routes/agents.py` | created, updated, deleted, set_default |
| Knowledge base | `routes/knowledge.py` | created, updated, deleted |
| Document | `routes/knowledge.py` | uploaded, deleted |
| Tool | `routes/tools.py` | created, updated, deleted |
| Connection | `routes/connections.py` | created, updated, deleted |
| User / Member | `routes/auth.py` | invited, role_changed, removed |
| API key | `routes/api_keys.py` | created, revoked |
| SSO config | `routes/auth.py` (3.1) | updated, enabled, disabled |
| Evaluation run | `routes/evaluation.py` | created |
| Webhook | `routes/webhooks.py` | created, updated, deleted |
| Org settings | `routes/auth.py` / settings | updated |

> **Consistency tip:** define the action strings as constants
> (`audit_actions.py` or an `Action` StrEnum) so the logger calls and the viewer's
> filter dropdown share one vocabulary. Avoid free-typed strings drifting apart.

**Checklist:**
- [ ] `Action` constants module.
- [ ] `audit.log(...)` after success in every route/action above; `before`/`after` on updates.

---

## E — `GET /audit-logs` endpoint

**File:** `apex/src/apex/api/v1/routes/audit_logs.py` *(new)* — register in `main.py`.

```python
router = APIRouter(prefix="/audit-logs", tags=["audit"],
                   dependencies=[Depends(require_enterprise)])

@router.get("")
async def list_audit_logs(
    principal=Depends(get_current_principal),   # org-admin only
    user_id: UUID | None = None, action: str | None = None,
    resource_type: str | None = None,
    start: datetime | None = None, end: datetime | None = None,
    limit: int = 50, offset: int = 0,
    repo: AuditLogRepository = Depends(...),
):
    rows, total = await repo.query(principal["org_id"], user_id=user_id, action=action,
                                   resource_type=resource_type, start=start, end=end,
                                   limit=limit, offset=offset)
    return {"items": [...], "total": total, "limit": limit, "offset": offset}
```

- Scope to the caller's `org_id` always (never cross-org).
- Restrict to org admins (or `audit:read` once 3.3 lands).

**Checklist:**
- [ ] Filterable, paginated, org-scoped, `require_enterprise` + admin.

---

## F — Portal audit-log viewer

**Files:** `portal/src/app/(dashboard)/settings/audit-logs/page.tsx` *(new)*,
`portal/src/lib/api/audit-logs.ts` *(new)*.

- Table: timestamp, user, action, resource, IP.
- Filters: user, action type (from the `Action` vocabulary), resource type, date range.
- Click a row → expand full `payload`; for updates render a before/after diff.
- "Export to CSV" — either client-side from the current filtered query, or a
  `GET /audit-logs/export.csv` streaming endpoint (preferred for large ranges).

**Checklist:**
- [ ] Viewer page with filters + expandable payload diff + CSV export.

---

## G — Tests

- **Unit** `tests/unit/services/test_audit_logger.py`: `log` writes expected row; a repo
  exception is swallowed (mutation not affected); X-Forwarded-For parsed; API-key
  principal → `user_email="apikey:..."`, `user_id=None`.
- **Integration** `tests/integration/api/test_audit_logs.py`: creating an agent writes an
  `agent.created` row; `GET /audit-logs` filters by action + date and paginates; org
  isolation (org A cannot read org B's logs); endpoint 404/403 in community edition.

---

## Completion criteria

- [ ] Every action in the matrix writes exactly one append-only `AuditLog` row with
      actor, resource, IP, user-agent, and (for updates) a before/after payload.
- [ ] A logging failure never breaks the user's action.
- [ ] `GET /audit-logs` is org-scoped, filterable, paginated, enterprise-only.
- [ ] Viewer shows the trail with diff + CSV export.
- [ ] Retention defers to 3.6 (`delete_older_than` exists, unused until 3.6 wires it).
- [ ] `docs/PROJECT_STATE.md` Phase 3.2 → ✅; `docs/DECISIONS.md` entry (append-only +
      email snapshot rationale; log-after-success-non-blocking; action-vocabulary constants).

---

## Files touched — quick reference

| File | Action |
|------|--------|
| `apex/src/apex/models/audit_log.py` | New — `AuditLog` |
| `apex/src/apex/models/__init__.py` | Import |
| `apex/src/apex/repositories/audit_log_repository.py` | New — `query`, `delete_older_than` |
| `apex/src/apex/services/audit_logger.py` | New — `AuditLogger` |
| `apex/src/apex/core/audit_actions.py` | New — action constants |
| `apex/src/apex/api/v1/routes/*.py` | Wire `audit.log(...)` per matrix |
| `apex/src/apex/api/v1/routes/audit_logs.py` | New — list/export endpoint |
| `apex/src/apex/api/main.py` | Register audit router |
| `portal/src/app/(dashboard)/settings/audit-logs/page.tsx` | New — viewer |
| `portal/src/lib/api/audit-logs.ts` | New — client |
| `docs/PROJECT_STATE.md`, `docs/DECISIONS.md` | Status + decision |
| `alembic/versions/` | One migration (audit_logs) |
