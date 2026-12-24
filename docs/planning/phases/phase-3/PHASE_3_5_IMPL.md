# Phase 3.5 — Implementation Plan (Usage quotas & cost caps)

**Spec:** `docs/planning/phases/PHASE_3_ENTERPRISE.md §3.5`
**Status:** Not started — **gated on Phase 1.5** (see prerequisites)
**Prerequisite reading:** `docs/PROJECT_STATE.md`, `CLAUDE.md`,
`apex/src/apex/services/chat_service.py` (counter increment + pre-check point),
`PHASE_1_5_RUNTIME_EXPOSURE.md §1.5.4` (per-agent rate limit + cost cap), and
`apex/src/apex/services/webhook_service.py` (firing the threshold event).

> **Two complementary levels — don't duplicate accounting.** Phase 1.5 adds the
> **per-agent** rate limit + cost cap (the perimeter for one external product). 3.5 adds
> the **per-org** monthly quota on top (tenant-wide ceiling for billing / runaway
> protection). Both increment **the same Redis counters** in `chat_service.py`. Reuse
> 1.5's per-call token/cost accounting and aggregate to the org here — do not write a
> second metering path.

> **Prerequisite check before starting:** confirm Phase 1.5's per-agent accounting is
> actually merged in `chat_service.py` (grep for the token/cost increment after a
> successful response). At the time this plan was written, that increment was **not yet
> present**. If 1.5 hasn't landed, build the minimal token/cost capture here as part of
> 3.5 and note it — but prefer landing 1.5 first so there's one accounting path.

---

## Architecture at a glance

```
chat(agent, ..., org_id):
  ── pre-check (before any model call):
        used = GET quota:{org}:{yyyymm}:tokens / :requests
        if used >= limit:  raise 429 {message, quota_reset_at}
  ── [existing RAG + tool + LLM call] ──
  ── post-success accounting (reuse 1.5's per-call usage):
        INCRBY quota:{org}:{yyyymm}:tokens  <tokens_used>
        INCR   quota:{org}:{yyyymm}:requests
        EXPIRE both → end of month (set once on key creation)
        pct = used / limit
        if crossed 80% or 100% (and not already fired this period):
            webhook.fire("quota.threshold_reached", {org, pct, period})
```

Counters are Redis (fast, atomic, TTL = end of month). The `OrgQuota` row holds the
*limits*; Redis holds the *usage*.

---

## Dependency order

```
A. OrgQuota model + migration                         (no deps)
B. OrgQuotaRepository                                  (needs A)
C. QuotaService (Redis counters: check, incr, reset)   (needs B)
D. Pre-check + post-increment in chat_service          (needs C, 1.5 usage capture)
E. quota.threshold_reached webhook event               (needs C + webhook_service)
F. GET /orgs/quota + admin set-quota endpoint          (needs B, C)
G. Portal usage chart in org settings                  (needs F)
H. Tests                                               (alongside)
```

---

## A — `OrgQuota` model

**File:** `apex/src/apex/models/org_quota.py` *(new)*

```python
class OrgQuota(BaseModel):
    __tablename__ = "org_quotas"
    organization_id: Mapped[UUID]        # FK orgs ON DELETE CASCADE, UNIQUE (one per org)
    monthly_token_limit: Mapped[int | None]    # None = unlimited
    monthly_request_limit: Mapped[int | None]  # None = unlimited
    alert_threshold_pct: Mapped[int]            # default 80
```

`None` limit = unlimited (no enforcement). Default behaviour for orgs without a row is
unlimited — fully backward compatible.

**Checklist:**
- [ ] `models/org_quota.py`; import; migration with UNIQUE on `organization_id`.

---

## B — `OrgQuotaRepository`

```python
class OrgQuotaRepository(BaseRepository[OrgQuota]):
    async def get_by_org(self, org_id) -> OrgQuota | None
    async def upsert(self, org_id, **limits) -> OrgQuota
```

**Checklist:** [ ] `get_by_org` + `upsert`.

---

## C — `QuotaService`

**File:** `apex/src/apex/services/quota_service.py` *(new)*

```python
def _key(org, kind): return f"quota:{org}:{datetime.utcnow():%Y%m}:{kind}"
def _seconds_to_month_end() -> int: ...   # for EXPIRE
def _reset_at_iso() -> str: ...           # first of next month, UTC, e.g. "2026-07-01T00:00:00Z"

class QuotaService:
    async def check(self, org_id) -> None:
        q = await repo.get_by_org(org_id)
        if not q: return                  # unlimited
        if q.monthly_token_limit and await redis.get(_key(org,"tokens")) >= limit: raise QuotaExceeded(reset_at)
        if q.monthly_request_limit and ...requests...: raise QuotaExceeded(reset_at)

    async def record(self, org_id, tokens: int) -> None:
        t = await redis.incrby(_key(org,"tokens"), tokens)
        r = await redis.incr(_key(org,"requests"))
        # set EXPIRE on first write of the period
        await self._maybe_fire_threshold(org_id, t, r, q)

    async def usage(self, org_id) -> dict:  # for GET /orgs/quota
        ...
```

- Set `EXPIRE` to month-end the first time a counter is created (guard with `SETNX`-style
  check or always `EXPIRE` after first `INCR` of the period).
- Threshold de-dup: track `quota:{org}:{yyyymm}:fired:{80|100}` so each webhook fires once.

**Checklist:**
- [ ] `check` (pre), `record` (post), `usage` (read); month-end TTL; threshold de-dup.

---

## D — Wire into `chat_service`

- **Pre-check** at the top of `chat(...)` (after resolving org, before model call):
  `await quota.check(org_id)` → raises `QuotaExceeded` → mapped to **429** with body
  `{"message": "Monthly usage quota reached", "quota_reset_at": "<iso>"}`.
- **Post-success** accounting: reuse the per-call `tokens_used` already computed for
  1.5's per-agent cost cap; call `await quota.record(org_id, tokens_used)`.
- Inject `QuotaService` via `build_chat_service`.

**Checklist:**
- [ ] Pre-check → 429 with `quota_reset_at`.
- [ ] Post-success `record(org, tokens)` reusing 1.5's usage capture.

---

## E — `quota.threshold_reached` webhook

Fire via the existing `WebhookService` at 80% and 100% (once each per period). Add
`quota.threshold_reached` to the subscribable event list; payload
`{organization_id, metric: "tokens"|"requests", pct, period: "2026-06", reset_at}`.

**Checklist:**
- [ ] New event name registered; fired once at 80% and 100% per period/metric.

---

## F — Endpoints

**File:** `apex/src/apex/api/v1/routes/orgs.py` (or extend the settings route) —
`require_enterprise`.

```
GET   /orgs/quota                 current usage vs limits + reset_at   (org member)
PUT   /orgs/{org_id}/quota        set limits + threshold               (enterprise admin)
```

**Checklist:** [ ] `GET /orgs/quota` (usage) + admin `PUT` to set limits.

---

## G — Portal usage chart

**Files:** `portal/src/app/(dashboard)/settings/usage/page.tsx` *(new)*,
`portal/src/lib/api/quota.ts` *(new)*.

- Bar/gauge: current-month tokens & requests vs. limit, with the alert-threshold marker.
- Reset date; admin-only limit editor.

**Checklist:** [ ] Usage chart with threshold marker + admin limit editor.

---

## H — Tests

- **Unit** `tests/unit/services/test_quota_service.py` (fakeredis): `record` increments +
  sets month-end TTL; `check` passes under limit, raises at/over limit with correct
  `reset_at`; threshold webhook fires once at 80% and once at 100%, not again; no row =
  unlimited (no-op).
- **Integration** `tests/integration/services/test_chat_quota.py` (Mock model): exceeding
  the request limit returns 429 with `quota_reset_at`; under limit increments counters;
  org isolation of counters.

---

## Completion criteria

- [ ] Per-org monthly token + request quotas enforced in `chat_service` (429 +
      `quota_reset_at` when exceeded).
- [ ] Counters are Redis, reset at month end, and **reuse** 1.5's per-call usage capture
      (single accounting path).
- [ ] `quota.threshold_reached` webhook fires once each at 80% and 100%.
- [ ] `GET /orgs/quota` + admin limit-setting; portal usage chart.
- [ ] Orgs without a quota row are unlimited (backward compatible).
- [ ] `docs/PROJECT_STATE.md` Phase 3.5 → ✅; `docs/DECISIONS.md` entry (per-org on top of
      per-agent; Redis counters w/ month-end TTL; once-per-period threshold de-dup).

---

## I — `QuotaExceeded` exception

**File:** `apex/src/apex/core/exceptions.py` *(currently empty — add here)*

```python
class QuotaExceeded(Exception):
    """Raised by QuotaService.check() when a monthly limit is reached."""
    def __init__(self, reset_at: str) -> None:
        super().__init__("Monthly usage quota reached")
        self.reset_at = reset_at  # ISO-8601, e.g. "2026-07-01T00:00:00Z"
```

**HTTP mapping** — in `apex/src/apex/api/v1/routes/chat.py`, the `chat_with_agent`
handler (and the public-plane equivalent) must catch this and raise a 429:

```python
from apex.core.exceptions import QuotaExceeded

# inside chat_with_agent, wrapping the service call:
try:
    result = await chat_service.chat(...)
except QuotaExceeded as exc:
    raise HTTPException(
        status_code=429,
        detail={"message": "Monthly usage quota reached", "quota_reset_at": exc.reset_at},
    )
```

The same catch block already exists for `ValueError` → 400 in the route; add
`QuotaExceeded` → 429 alongside it.

**Checklist:** [ ] `QuotaExceeded` in `exceptions.py`; [ ] caught → 429 in chat route.

---

## J — Migration (Alembic column declarations)

No existing project migrations to reference — here is the full Alembic `upgrade` body:

```python
def upgrade() -> None:
    op.create_table(
        "org_quotas",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("monthly_token_limit", sa.BigInteger(), nullable=True),
        sa.Column("monthly_request_limit", sa.Integer(), nullable=True),
        sa.Column("alert_threshold_pct", sa.Integer(), nullable=False, server_default="80"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", name="uq_org_quotas_organization_id"),
    )
    op.create_index("ix_org_quotas_organization_id", "org_quotas", ["organization_id"])

def downgrade() -> None:
    op.drop_index("ix_org_quotas_organization_id", table_name="org_quotas")
    op.drop_table("org_quotas")
```

Generate the file with:
```
poetry run alembic revision --autogenerate -m "add org_quotas table"
```
then replace the generated `upgrade`/`downgrade` bodies with the above (autogenerate
may not detect the new model if it isn't imported yet — add the import to
`apex/src/apex/models/__init__.py` first).

**Checklist:** [ ] Migration generated + bodies verified; `alembic upgrade head` passes.

---

## K — `chat_service.py` wiring (exact injection + insertion points)

### Constructor injection

Add `quota_service` as an optional kwarg — same pattern as `guardrail_service`:

```python
# __init__ signature (add after webhook_service):
quota_service=None,          # QuotaService | None

# body:
self.quota_service = quota_service
```

### `get_chat_service` factory in `chat.py` (lines ~85–110)

```python
from apex.services.quota_service import QuotaService
from apex.repositories.org_quota_repository import OrgQuotaRepository

# inside get_chat_service, before `return ChatService(...)`:
quota_service = QuotaService(
    repo=OrgQuotaRepository(db),
    redis=request.app.state.redis,          # same redis already on app.state
    webhook_service=webhook_svc,            # reuse the webhook_service built above
)

# add to ChatService(...) constructor call:
quota_service=quota_service,
```

`webhook_service` is not yet wired into `get_chat_service` (currently `None` in the
constructor call at line 100). Wire it here too — build it the same way the webhooks
route does (from `WebhookRepository` + `WebhookDeliveryRepository` + `redis`).

### Pre-check insertion point

Insert **after** the org-membership check (line ~224,
`if agent.organization_id != organization_id: raise ValueError(...)`)
and **before** model creation (line ~239, `model = self._create_model(...)`):

```python
if self.quota_service:
    await self.quota_service.check(organization_id)   # raises QuotaExceeded if over limit
```

### Post-record insertion point

Insert **after** the `chat_event_repo.record(...)` block (line ~543) and **before**
the `webhook_service.fire_event("conversation.ended", ...)` block (line ~547):

```python
if self.quota_service and result.response.usage:
    tokens = result.response.usage.total_tokens or 0
    await self.quota_service.record(organization_id, tokens)
```

`result.response.usage.total_tokens` is already extracted at this point (see lines
484–491 where `usage_response` is built from the same field).

### Webhook event — no registration needed

`WebhookService.fire_event` looks up subscribers dynamically via
`webhook_repo.list_enabled_for_event(org_id, event)`. There is no hardcoded allowlist
to update. Firing `"quota.threshold_reached"` from `QuotaService` works as-is;
operators subscribe by setting that string in their webhook's `events` JSON array.
The only required change: document the new event name in the webhook API docs /
subscriber UI (portal webhook editor).

**Checklist:**
- [ ] `quota_service` optional kwarg in `ChatService.__init__`
- [ ] `QuotaService` built and passed in `get_chat_service`
- [ ] `webhook_service` also wired in `get_chat_service` (currently `None`)
- [ ] Pre-check after org check, before model creation
- [ ] Post-record after `chat_event_repo`, before `conversation.ended` webhook

---

## Files touched — quick reference

| File | Action |
|------|--------|
| `apex/src/apex/models/org_quota.py` | New — `OrgQuota` |
| `apex/src/apex/models/__init__.py` | Import |
| `apex/src/apex/repositories/org_quota_repository.py` | New |
| `apex/src/apex/services/quota_service.py` | New — counters + threshold |
| `apex/src/apex/services/chat_service.py` | Pre-check + post-record |
| `apex/src/apex/api/v1/routes/chat.py` | Inject `QuotaService` |
| `apex/src/apex/api/v1/routes/orgs.py` | `GET /orgs/quota` + admin `PUT` |
| `apex/src/apex/core/exceptions.py` | Add `QuotaExceeded` |
| `apex/src/apex/services/webhook_service.py` | No code change — event fires dynamically |
| `portal/src/app/(dashboard)/settings/usage/page.tsx` | New |
| `portal/src/lib/api/quota.ts` | New |
| `docs/PROJECT_STATE.md`, `docs/DECISIONS.md` | Status + decision |
| `alembic/versions/` | Migration (org_quotas) |
