# Phase 3 — Enterprise Tier — Implementation Plans

**Spec:** `docs/planning/phases/PHASE_3_ENTERPRISE.md`
**Goal:** Ship the features that close enterprise deals and justify the annual license.
**Gate:** Every feature here sits behind the existing `require_enterprise` dependency
(`apex/src/apex/api/dependencies.py:43`, which checks `settings.is_enterprise`).

Each sub-phase has its own agent-executable implementation plan in this folder. They
follow the same format as `PHASE_2_4_IMPL.md` / `PHASE_2_5_IMPL.md`: spec ref →
prerequisite reading → key-conventions callout → dependency order → lettered task
sections with code sketches + checklists → completion criteria → files-touched table.

---

## Sequencing

The spec is explicit: **3.1 (SSO) and 3.2 (Audit logs) are the most common deal
blockers — ship them first.** The rest can be parallelized.

| # | Plan | Why it matters | Depends on |
|---|------|----------------|------------|
| 3.1 | [SSO / SAML](PHASE_3_1_IMPL.md) | First thing enterprise IT asks for | — |
| 3.2 | [Audit logs](PHASE_3_2_IMPL.md) | Compliance / SOC 2 prerequisite | — (3.6 consumes it) |
| 3.3 | [Advanced RBAC](PHASE_3_3_IMPL.md) | Custom roles, per-agent perms | extends existing `require_scope` |
| 3.4 | [PII redaction](PHASE_3_4_IMPL.md) | HIPAA / GDPR | Phase 1.2 guardrails, `chat_service` |
| 3.5 | [Usage quotas & cost caps](PHASE_3_5_IMPL.md) | Billing / runaway protection | **Phase 1.5 per-agent accounting**, webhooks (2.1) |
| 3.6 | [Retention policies](PHASE_3_6_IMPL.md) | GDPR erasure / data minimisation | 3.2 (audit), eval worker |
| 3.7 | [Agent versioning & rollback](PHASE_3_7_IMPL.md) | Safe prompt changes | `agent_service` PATCH path |
| 3.8 | [Fine-tuning data export](../../archive/PHASE_3_8_IMPL.md) — removed in E7 | Eval scores → training signal | evaluation + saved conversations (stubs exist) |

---

## Cross-cutting conventions (read once, applies to all eight)

1. **Enterprise gate.** Add `dependencies=[Depends(require_enterprise)]` on every new
   router (or per-route). `require_enterprise` already exists — do not invent a new
   gate. Community edition must continue to import the modules without the routes
   being reachable.

2. **Layering (non-negotiable).** Route → Service → Repository → Model. SQL only in
   repositories; LLM calls only in services (via `AgentRuntime`, `apex/src/apex/runtime/`). See root `CLAUDE.md`.

3. **Reuse existing primitives.** Several Phase 3 items have scaffolding already:
   - RBAC: `ROLE_PERMISSIONS`, `expand_permissions`, `has_permission`, `require_scope`
     in `core/security.py` + `api/dependencies.py`. 3.3 extends these with DB-backed
     custom roles — it does **not** replace them.
   - Crypto: `encrypt_secret`/`decrypt_secret` (Fernet), `hmac_sha256`,
     `sign_webhook_payload` in `core/security.py`. 3.1 reuses these for SAML state
     signing; nothing new.
   - Quota counters (3.5) reuse the **per-agent** Redis accounting from Phase 1.5 and
     aggregate to the org. Verify 1.5 shipped first (see 3.5 prerequisites).
   - Empty stubs already exist for fine-tuning (`models/fine_tuning.py`,
     `services/fine_tuning_service.py`, `routes/fine_tuning.py`) — 3.8 fills them.

4. **Docs write-back (required by the commit-msg hook).** Any commit touching
   `apex/`/`portal/` (`hooks/commit-msg`) needs a `docs/DECISIONS.md` entry in the same commit,
   and flip the relevant row in `docs/PROJECT_STATE.md` when a sub-phase ships.

5. **Migrations.** Each model addition → one Alembic autogenerate migration; verify FK
   `ON DELETE CASCADE` and indexes by hand before committing.
