# Project State — Apex

**This is the single source of truth for "what's done" and "what's true now."**
Read this first to orient; it exists so the AI (and you) can reason about status
without re-reading the whole codebase. Keep it current — when a feature ships or a
non-obvious fact is discovered, update this file in the same commit.

- Stable architecture, rules, and navigation live in `CLAUDE.md` (rarely changes).
- The **why** behind changes lives in `docs/DECISIONS.md` (append-only).
- The forward plan lives in `docs/planning/` (ROADMAP + phases).
- This file is the **present**: status + evolving facts.

_Last updated: 2027-01-02 (quality loop docs: README positioning, docs/ci.md, docs/packs.md)_

---

## Active focus

**Quality loop** — one-command install, replay/checks, CLI + Action, improve loop and packs are in `main`; docs in `README.md`, `docs/ci.md`, `docs/packs.md`. Plan: `planning/quality-loop/`. (Before it: the E7 scope cut, `planning/rebuild/E7_SCOPE_CUT.md`.)

---

## Pending / open items

Things that are done in code but not yet fully verified, or loose ends that need a follow-up.
Clear an item by moving it to the relevant "done" row in the Status table, or deleting it once confirmed resolved.

| Item | Phase | Blocking? | Notes |
|------|-------|-----------|-------|
| E2E SSO round-trip with a real IdP | 3.1 | No | Needs enterprise package (`SsoService` + python3-saml) installed. Test IdP: mocksaml.com or Okta/Azure dev tenant. Run `ngrok http 8000` to expose a public ACS URL. |

---

## Status by area

| Area | Status | Notes |
|------|--------|-------|
| Auth (JWT, register/login/refresh) | ✅ Done | |
| Agents (CRUD, tools, KB, model refs) | ✅ Done | + accepted MIME types per agent |
| Knowledge base + RAG + pgvector | ✅ Done | |
| Chat API + conversation state (Postgres `conversation_states`, 1d sliding TTL, hourly `conversation_state_cleanup`) | ✅ Done | emits ChatEvent per request |
| Consumer experience | ✅ Done | `end_user` role, invite/accept flow, `/chat`, role-based redirect |
| Evaluation — runs, scoring, human review | ✅ Done | full closed loop |
| Evaluation — batch/parallel | ✅ Done | `asyncio.gather` + semaphore |
| Evaluation — score trends | ✅ Done | Recharts, 7/30/90-day |
| Evaluation — test suites + regression | ✅ Done | compare delta per conversation |
| Evaluation — replay (agent-ci B2) | ✅ Done | `POST /evaluation/test-suites/{id}/run` takes `target`: `live` (default), `draft`, `version:N` ask the agent again (`ReplayService` → `ChatService` with a detached `AgentView`, principal `replay:{run}:{item}`, `source="replay"`) and judge the new transcript (stored in `evaluation_scores.replayed_messages`); `saved` re-judges the saved answers. Non-GET API tools return a stub in replay; no webhooks; quota counts; monitoring hides `replay` unless `?include_replay=true`. |
| Evaluation — checks + run on change (agent-ci B3) | ✅ Done | `POST /evaluation/test-suites/{id}/check {target: draft\|version:N\|live, baseline_run_id?, max_drop=0.3, min_score?, max_regressed_items?}` starts the target replay run and (no `baseline_run_id`) a fresh `live` replay run with the same judge (explicit judge, else the baseline's, else the suite's latest run's); `GET /evaluation/checks/{id}` gives status, `passed`, overall before/after/delta, per-item delta with both answers, the regressed items and the errored items (no score on one side; they fail the gate). Pure `check_gate.evaluate_gate`; table `evaluation_checks` (migration `f8c5e1b6d430`); the evaluation job completes the check when both runs end and fires webhook `check.completed`. Suites have `run_on_change`: saving a draft queues a check, a document upload/delete in a knowledge base an agent uses queues a `live` run (job `suite_run`, deduped per suite+target, runs 5 min after the first change). Worker replays use the same guardrail providers as the API (`guardrails/bootstrap`). |
| Agent manifest `apex.yaml` (agent-ci B4) | ✅ Done | `apex/manifest/` (schema v1 + pure `manifest_to_config`), `ManifestService`, `POST /manifest/apply` (`draft`/`ship`/`create`, via `put_draft`/`ship_draft`, partial over live), `GET /agents/{id}/manifest`; judge and suites upserted by name. `docs/manifest.schema.json` is checked by a unit test; `packs/*/apex.yaml` are validated by a test (no packs yet). |
| Pack installer (packs D1) | ✅ Done | `apex/packs/` (safe zip extraction, pack loader), `PackService`; `GET /packs`, `POST /packs/{name}/install`, `POST /packs/install` (zip, needs `agents:create` + `knowledge:create`); `apex pack install <folder \| git-url>` (CLI clones locally and uploads a zip). Built-in packs live in `packs/` (copied into the image, `APEX_PACKS_DIR`); D3/D4 add the first ones. Hardened (PKfix): no YAML aliases/merge keys, 64 KB manifest, 20 MB zip text cap, central-directory check, cleanup of failed installs, 20/min org rate limit. |
| CLI + GitHub Action (agent-ci B5) | ✅ Done | `cli/` (`apex-cli`, httpx + typer, pip-installable, hashed `requirements.lock` for the Action): `apex push` (knowledge files by name + sha256, marked `managed_by: apex-cli`, via the documents API; `POST /manifest/apply` as draft, which on a missing agent creates it and stores the same draft), `apex test` (starts `POST /evaluation/test-suites/{id}/check` per suite, polls `GET /evaluation/checks/{id}`, exit 1 on fail, `--markdown`), `apex ship`, `apex export`. Composite action `actions/check` (push, test, one PR comment found by `<!-- apex-check -->`, fail on regression). CI job `cli` in `backend.yml` (not a required check). Guide: `docs/ci.md`. |
| Evaluation — weak spot clustering | ✅ Done | |
| Monitoring | ✅ Done | ChatEvent model, MonitoringService, `/monitoring` routes + portal page |
| Multi-tenancy (org + members + roles) | ✅ Done | org isolation verified (Phase 0 audit complete) |
| OSS readiness (Phase 0) | 🟡 Partial | LICENSE, enterprise gate, docs. Public repo `anqahq/apex-platform`. CI green on every check since 2026-12-24 (E0B), and all 12 checks are required on `main`. See `planning/rebuild/E0_PUBLIC_AND_CI.md` |
| Docker Compose dev stack | ✅ Done | |
| Self-querying RAG (Phase 1.1) | ✅ Done | `QueryParser` + `self_querying_enabled` agent flag + portal toggle |
| Scores → improvement loop (improve-loop C1–C3) | ✅ Done | `POST /evaluation/improvements` (fix suggester: asks the org's judge model for a diagnosis, new instructions and missing topics for a weak-spot cluster; writes only the agent's draft, a "Weak spot: <theme>" suite and a check of the draft on it, never the live config). Portal: **Evaluation → Weak Spots** → **Suggest a fix** (`ImprovementPanel`: edit and **Save as draft**, **Open the check**), check page `/evaluation/checks/[checkId]` (Before / After / Change per item, **Ship draft** with confirm). A person always ships; no auto-ship. Plan: `planning/quality-loop/`. |
| Schema definition | ❌ TODO | no LLM-driven schema analysis |
| Guardrails (Phase 1.2) | ✅ Done | Provider registry (`apex/guardrails/`): Pattern, Noop, Lakera, Perspective. `GuardrailService` orchestrator. `guardrail_config` per-check schema `{checks: {injection, toxicity, off_topic, confidence}, max_*_chars}`. Portal UI + `low_confidence` flag. Credentials via existing connections table. |
| Production hardening — auth + rate limiting + input validation (Phase 1.3) | ✅ Done | JWT 15 min, refresh tokens + rotation, brute-force lockout. Rate limiting: IP/user/org-keyed. Input validation: chat 8000-char cap, file MIME allowlist + 50 MB cap + filename sanitization. `/health` (DB+Redis probe, 200/503), `/ready` (startup gate), JSON structured logging (prod), `error_type` stripped from 500 in prod. |
| External runtime & agent sessions (Phase 1.5) | ✅ Done | `/api/v1/public` runtime plane (manifest + chat). `AgentPublicToken` model (bcrypt hash + HMAC fast-hash, origin allowlist, per-token rate limit). `AgentSession` principal; `principal: str` replaces `user_id: UUID` in conversation state (Redis key `apex:{principal}:*`). `get_agent_session` dependency (token validation, origin check, rate limit). Control-plane CRUD (`POST/GET/DELETE /agents/{id}/public-tokens`) + portal `EmbedTokensCard`. `source` + `token_id` columns on `chat_events`. Migration `d26423c772a8`. Deployment guide: `docs/deployment/EXTERNAL_RUNTIME.md`. |
| Background triggers (Phase 1.4) | ✅ Done — optional (`APEX_FEATURES=schedules`, off by default) | `AgentSchedule` model + migration, `ScheduleRepository`, `ScheduleService` (CRUD + `fire()`), REST endpoints `/agents/{id}/schedules`, `schedule_tick` periodic job (30s) in the single job worker. Portal: `SchedulesCard` on agent edit page (list, toggle, delete, inline create). |
| Webhooks (Phase 2.1) | ✅ Done — optional (`APEX_FEATURES=webhooks`, off by default) | Models + migration, repositories, Fernet/HMAC security helpers, WebhookService (fire + deliver + retry + auto-disable), `webhook_delivery` jobs in the job worker, fire_event hooks wired into ChatService/EvaluationService/MonitoringService/agents route. REST endpoints (7 endpoints incl. /test), portal UI (WebhooksCard + settings page + nav link), unit + integration tests. |
| Org API keys (Phase 2.2) | ✅ Done | `ApiKey` model + migration (dual-hash: bcrypt + HMAC `key_fast_hash`, indexed). `ApiKeyRepository`. `generate_api_key` in `security.py` (`apex_` prefix, same one-time-plaintext contract as AgentPublicToken). `get_current_principal` dependency (JWT-or-API-key, same dict shape, routes by `apex_` prefix). `require_scope` factory. `check_api_key_rate_limit` (600 req/min ceiling). All 10 control-plane route files migrated to `get_current_principal`. REST endpoints: `POST/GET/DELETE /api-keys` (JWT-only management). Portal: `ApiKeysCard` (create with scope checkboxes + expiry, one-time reveal banner, revoke with confirm), settings page + Sidebar nav link. |
| Web chat widget (Phase 2.3) | ✅ Done | `portal/widget/src/{index,Widget,api,styles}`, Vite IIFE build (`npm run build:widget` → `portal/public/widget.js`, 48 kB gzip), Shadow DOM isolation, session continuity via X-Apex-Session, 401/403 inline errors. Portal: `EmbedTokensCard` snippet generator with theme/position/welcome-message controls + per-token snippet template viewer. Tests: 4 Playwright tests (bubble mount, conversation_id continuity, 401/403 inline errors) — fully mocked, no backend. CI: widget build + gzip budget assertion in frontend.yml. |
| SSO / SAML (Phase 3.1) | ✅ Done — optional (`APEX_FEATURES=sso`, off by default) | `SsoConfig` model + migration (`add_sso_configs`). `SsoConfigRepository`. Community seam: `sso_registry.py` — `SsoHandler` Protocol + relay-state helpers + `register_sso_handler`/`get_sso_handler`. SAML stubs: `GET/POST /auth/saml/{slug}/{login,acs,metadata}` — delegate to registered handler, 404 if none. Config CRUD: `GET/PUT /auth/sso` (enterprise-gated, plain DB ops). `force_sso` blocks password login. Portal (community): `/auth/sso-callback` page. Enterprise (private): `SsoService` (python3-saml), `SsoCard`, settings/sso page. School B pattern — enterprise code never in the public repo. |
| Audit logs (Phase 3.2) | ✅ Done | `AuditLog` model (append-only, no updated_at) + migration `add_audit_logs`. `AuditLogRepository` (create + filtered query + delete_older_than). `AuditLogger` service (swallows own errors, X-Forwarded-For aware, API-key attribution). `Action` StrEnum vocabulary (`core/audit_actions.py`). `audit.log(...)` wired into all 10 resource types (agents, KB, documents, tools, connections, members, API keys, SSO config, eval runs, webhooks). `GET /audit-logs` (enterprise-only, org-admin, filterable+paginated). Portal viewer: filter by action/resource/date, expandable payload diff, CSV export. Unit + integration tests. Retention hook (`delete_older_than`) exists for Phase 3.6. |
| Advanced RBAC (Phase 3.3) | ✅ Done — optional (`APEX_FEATURES=custom_roles`, off by default) | `Role` + `RoleAssignment` models + migration `add_rbac_roles` (seeds built-ins, backfills existing members). `RoleRepository` (CRUD, assign/unassign, `seed_builtins` idempotent). `RoleService.resolve_permissions` (union of multi-role assignments, legacy `ROLE_PERMISSIONS` fallback, `expand_permissions`). `require_permission(perm)` dependency (alias over `has_permission`, works for JWT + API-key principals). JWT permissions baked from `resolve_permissions` at login/refresh/switch. Built-in system roles (`admin`, `agent_builder`, `analyst`, `end_user`) seeded per-org; `is_system=True` guards against edit/delete. Hardcoded `membership.role == "org_admin"` checks in `auth.py` replaced with `require_permission`. REST: `GET/POST/PATCH/DELETE /roles` + member assign/unassign/list. Portal: `/settings/roles` page with permission picker. Unit tests: union, wildcard expansion, legacy fallback. Integration tests: seed-on-create, system-role protection, org isolation. |
| Agent versioning & rollback (Phase 3.7) | ✅ Done — always on | `AgentVersion` model + migration `19e79ba12d30`. `AgentVersionRepository`. Snapshot-before-edit in `update_agent`; v1 on create. `restore_version` (snapshot-before-restore + re-sync tool/KB rows + scalar fields). `GET/GET/POST /agents/{id}/versions(/n/restore)` (always on). Drafts: `agents.draft_config`, `GET/PUT/DELETE /agents/{id}/draft` (partial bodies are filled from the live config), `POST /agents/{id}/draft/ship` (records a "before shipping draft" version, applies via `_apply_config`, records the shipped config with the note; migration `e7b4d0a5c329`). Portal: `VersionHistoryDrawer` (version list, two-version diff, restore with confirm). Unit + integration tests. |
| Retention policies (Phase 3.6) | ✅ Done — optional (`APEX_FEATURES=retention`, on by default) | `RetentionPolicy` model; `RetentionPolicyRepository`; batched `delete_older_than` on `ChatEvent`, `EvaluationScore`, `SavedConversation`, `AuditLog`; `retention_worker.run_once` (per-org, per-policy try/except); daily `retention_purge` periodic job (dedupe key per UTC day); `GET/PUT /orgs/retention` (enterprise-gated, audit-floor guard); portal settings page with enable confirm dialog. Conversation state is purged by a SQL delete scoped to the policy org's agents. |
| Usage quotas (Phase 3.5) | ✅ Done | `OrgQuota` model + migration `add_org_quotas` (UNIQUE on `organization_id`, ON DELETE CASCADE). `OrgQuotaRepository` (`get_by_org`, `upsert`). `QuotaService` (Redis counters `quota:{org}:{yyyymm}:tokens/requests`; month-end TTL set on first INCR of period; `check` raises `QuotaExceeded`; `record` increments + fires threshold webhook). `QuotaExceeded` exception in `core/exceptions.py` → 429 with `quota_reset_at` in chat route. Pre-check after org validation, post-record after `chat_event_repo` in `ChatService`; both wired via `get_chat_service`. `quota.threshold_reached` webhook fires once per metric per threshold (80% + 100%) via Redis `SET NX` de-dup. `GET /orgs/quota` (current usage) + `PUT /orgs/{id}/quota` (admin limit setter), both enterprise-gated. Portal: `/settings/usage` page with bar/gauge per metric, alert-threshold marker, admin limit editor. Orgs without a quota row are unlimited (no-op `check`). |
| PII redaction (Phase 3.4) | ✅ Done | `pii_config` JSON column on `Agent` + migration `add_agent_pii_config`. `PiiDetector` (regex: email/phone/credit_card+Luhn/ssn/custom; LLM: name+address via `AgentRuntime`) + `redact()` (right-to-left span replacement, tag/full modes). Wired pre-/post-LLM in `ChatService`: `pii_input_action` (off/redact/block) applied before model sees message; `pii_output_action` applied after. Block: fail-closed if LLM scan failed; redact: fail-open. Audit via `AuditLogRepository` (counts per category/direction, never raw PII; `user_email="system"` for pipeline entries). `PiiDetector` + `AuditLogRepository` injected into `ChatService` via `get_chat_service`. API schemas + agent service + agents route updated. Portal: PII card on agent editor (input/output action selectors, category checkboxes with LLM badges, custom-pattern textarea). Community guardrail path (Phase 1.2) untouched — PII is enterprise-gated via `pii_config` presence. Unit tests: regex detection, Luhn, span merge, redact, LLM mock. Integration tests: redact/block input+output, audit counts, clean-message pass-through, community path unchanged. |
| Channel integrations | ❌ TODO | Slack, email, SMS — build on Phase 1.5 agent sessions (Phase 2) |
| Production hardening | ❌ TODO | rate limiting, audit logs, advanced RBAC, secrets, scaling |

---

## Removed (E7)

Fine-tuning data export (`POST /evaluation/export`) and the `training` page, experiments and the `experiments` page, playbooks, and the placeholders `agent_factory.py` / `agent_executor.py` were removed; they live in git history. No migration was needed: none of their tables was ever created.

---

## Facts worth caching (non-obvious, stable)

- Status was historically duplicated across CLAUDE.md, MEMORY.md, ROADMAP.md,
  IMPLEMENTATION_PLAN_V2.md, and dev/TODO.md. **This file supersedes all of them
  for status.** `dev/` is gitignored (local scratch), so it can't be shared truth.
- `examples/sample-knowledge-base/` is **RAG test data** (brightfield sample
  policies), not an AI knowledge base. Don't confuse the two.
- RAG retriever entry point: `apex/src/apex/ml/rag/retriever.py`.
  `VectorEmbedding.metadata` already exists in the schema (ready for self-querying).

---

## Upgrade notes

- **E3 (agent runtime):** `AGENT_RUNTIME` is now `Literal["langgraph"]`. A deployment that still sets `AGENT_RUNTIME=conduit` **fails at startup**: remove the variable or set it to `langgraph`. New optional `PROVIDER_REQUEST_TIMEOUT_SECONDS` (default 60). Usage and quota now sum all model calls of a request (agent loop, RAG generation, guardrails, PII scans).

---

## How to update this file

- A feature ships → flip its row to ✅ and add a one-line note.
- A non-obvious, stable fact surfaces (an invariant, a gotcha, a key path) → add it
  under "Facts worth caching." Don't store things cheap to re-derive from code
  (exact signatures, full field lists) — those go stale and lie.
- Bump _Last updated_.
