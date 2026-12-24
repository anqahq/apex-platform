# E7: Scope cut

Factory: epic `apex-rebuild` · feature `e7-scope-cut` (branch `feature/e7-scope-cut`)

## Goal

Apex shows a focused product: agents, knowledge, tools, chat, evaluation, monitoring,
tenancy. Features with no user are removed or hidden behind feature flags, together with
their portal pages, so every remaining line can be explained and is tested. Deleted code
stays in git history.

## Facts (2026-12-24)

- Backend routes: `agents, api_keys, audit_logs, auth, chat, connections, evaluation,
  experiments, fine_tuning, knowledge, model_refs, monitoring, orgs, playbooks, roles,
  schedules, schemas, tools, webhooks` (`apex/src/apex/api/v1/routes/`).
- Portal pages: `agents, connections, evaluation, experiments, home, knowledge, models,
  monitoring, settings, setup, team, test-agent, tools, training`
  (`portal/src/app/(dashboard)/`).
- Placeholders: `agent_factory.py`, `agent_executor.py`, the fine-tuning trainer
  (export exists; training does not).

## Decisions to confirm before T2 (operator)

Default for each: **remove** (R) or **hide behind a flag** (F).

| Feature | Default | Note |
|---|---|---|
| Fine-tuning (export + trainer placeholder) + `training` page | R | Not training; just export |
| Experiments + `experiments` page | R | Merge any unique comparison into eval regression |
| Playbooks | R | |
| Schedules + schedule worker | F | Useful for proactive agents later |
| Webhooks + webhook worker | F | Useful for client integrations |
| SSO registry | F | Enterprise ask only |
| Roles beyond owner/admin/member | F | |
| Retention worker | F | Compliance story |
| Agent versioning | F | Good interview story; keep if tests are solid |

## Tasks

### T1: Feature flag mechanism
Outcome: pull-request
Depends on: none
Scope:
- `settings.features: set[str]` from `APEX_FEATURES` (comma-separated). A
  dependency `require_feature("webhooks")` returns 404 when off; routers for flagged
  features are only included when on. `GET /api/v1/meta/features` returns the
  enabled set for the portal.
- Portal hides navigation and pages for disabled features using that endpoint.
Done when:
- Unit tests for flag parsing and the dependency; a disabled feature's routes 404.

### T2: Remove fine-tuning, experiments and playbooks
Outcome: pull-request
Depends on: T1, operator confirmation of the table above
Scope:
- Delete routes, services, repositories, models (with an Alembic migration that
  drops their tables), tests and portal pages/API clients for the R rows.
- Delete placeholder files `agent_factory.py`, `agent_executor.py`.
Done when:
- Full test suite, portal type-check and Docker build pass; no dead imports.

### T3: Put F features behind flags
Outcome: pull-request
Depends on: T1
Scope:
- Gate routers, workers/periodic jobs and portal pages for the F rows with T1's
  mechanism. Default: all F features off.
Done when:
- With defaults, those endpoints 404 and pages are hidden; with flags on, existing
  tests for them pass.

### T4: Docs match the code
Outcome: pull-request
Depends on: T2, T3
Scope:
- Rewrite `README.md` feature list, `docs/PROJECT_STATE.md`, `docs/architecture.md`,
  `docs/api.md` and `CLAUDE.md` to the cut scope; mark flagged features as optional.
- Remove or archive stale plans under `docs/planning/phases/` that describe removed
  features.
Done when:
- Every feature named in the README exists and is tested; no doc claims a removed feature.
