# Phase 3 — Enterprise Tier

**Goal:** Build the features that close enterprise deals and justify the annual license price.
**Estimated effort:** 6–10 weeks (can be parallelized across 3.1–3.8)
**Gate:** All features behind `require_enterprise` dependency (Phase 0.4)

The ordering within this phase matters. 3.1 and 3.2 are the most common deal blockers — ship them first.

---

## 3.1 SSO / SAML

**Why first:** SSO is the first thing an enterprise IT or security team asks for before approving any SaaS or self-hosted tool. Without it, you cannot close deals at companies with 50+ employees.

> **Scope: org members (control plane).** This is SSO for the people who log into the
> portal to build/evaluate agents. It is distinct from the **federated end-user identity**
> in [Phase 1.5's enterprise tier](PHASE_1_5_RUNTIME_EXPOSURE.md#tier-split), which verifies
> a signed identity for *external runtime users* of an agent (no portal account). Different
> principals, different code paths — don't merge them.

### Tasks

- [ ] `SsoConfig` model:
  - `org_id`, `provider` (okta | azure_ad | google | generic_saml)
  - `metadata_url` (IdP metadata URL) or `metadata_xml` (paste)
  - `entity_id`, `acs_url` (auto-generated based on org slug)
  - `attribute_mapping` JSONB — map IdP attributes to Apex fields (email, first_name, last_name, role)
  - `enabled: bool`, `force_sso: bool` (if true, password login is disabled)

- [ ] SAML 2.0 SP implementation using `python3-saml`:
  - `GET /auth/saml/{org_slug}/login` — redirect to IdP
  - `POST /auth/saml/{org_slug}/acs` — assertion consumer service, validate assertion, create/update user, issue JWT
  - `GET /auth/saml/{org_slug}/metadata` — serve SP metadata XML for IdP configuration

- [ ] On successful SAML assertion:
  - Look up user by email in org
  - If not found: auto-provision with role from IdP attribute (or default `end_user`)
  - If found: update name/role from IdP attributes
  - Issue standard Apex JWT (same session flow as password login)

- [ ] Portal UI in org settings → "SSO" tab:
  - Provider selector (Okta, Azure AD, Google, Generic SAML)
  - Paste IdP metadata XML or enter metadata URL
  - Show SP metadata for copy (entity ID, ACS URL)
  - Test SSO connection button
  - "Force SSO" toggle (disables password login)
  - Active sessions list

**Key files:**
```
apex/src/apex/models/sso.py
apex/src/apex/repositories/sso_repository.py
apex/src/apex/services/sso_service.py
apex/src/apex/api/v1/routes/auth.py          ← add SAML endpoints
portal/src/app/(dashboard)/settings/sso/
```

---

## 3.2 Audit logs

**Why second:** Compliance teams need an audit trail before approving any tool that touches company data. This is also required for SOC 2 Type II.

**Every state-changing action must be recorded:** who did it, what they did, on what resource, from where, and when.

### Data model

```python
AuditLog:
  org_id, user_id, user_email (snapshot),
  action (e.g. "agent.created", "document.deleted", "user.invited"),
  resource_type, resource_id,
  ip_address, user_agent,
  payload JSONB (before/after snapshot for updates),
  created_at
```

### Actions to log

| Resource | Actions |
|----------|---------|
| Agent | created, updated, deleted, set_default |
| Knowledge base | created, updated, deleted |
| Document | uploaded, deleted |
| Tool | created, updated, deleted |
| Connection | created, updated, deleted |
| User / Member | invited, role_changed, removed |
| API key | created, revoked |
| SSO config | updated, enabled, disabled |
| Evaluation run | created |
| Webhook | created, updated, deleted |
| Org settings | updated |

### Tasks

- [ ] `AuditLog` model + migration (no soft-delete, append-only)
- [ ] `AuditLogger` service — `log(action, resource_type, resource_id, payload, request)` — async, non-blocking
- [ ] Wire `AuditLogger` into all routes listed above (after successful mutation, before returning)
- [ ] `GET /audit-logs` endpoint — filterable by user, action, resource_type, date range; paginated; enterprise only
- [ ] Portal UI — audit log viewer in org settings:
  - Table with filters: user, action type, date range
  - Click row to expand full payload (before/after diff for updates)
  - Export to CSV button
- [ ] Retention: honour Phase 3.6 retention policy for audit logs

**Key files:**
```
apex/src/apex/models/audit_log.py
apex/src/apex/repositories/audit_log_repository.py
apex/src/apex/services/audit_logger.py
apex/src/apex/api/v1/routes/audit_logs.py
portal/src/app/(dashboard)/settings/audit-logs/
```

---

## 3.3 Advanced RBAC

**What:** Custom roles and per-agent permissions beyond the basic `org_admin` / `end_user` split.

**Built-in roles to ship with:**
- `admin` — full access
- `agent_builder` — create/edit agents, knowledge bases, tools; no org settings, no billing
- `analyst` — read-only access to evaluation, monitoring, and conversations
- `end_user` — chat only (already exists)

### Tasks

- [ ] `Role` model — `name`, `org_id`, `permissions: list[str]` JSONB (e.g. `["agents:write", "evaluation:read"]`)
- [ ] `RoleAssignment` model — `user_id`, `role_id`, `org_id`
- [ ] Permission strings: `{resource}:{action}` — `agents:read`, `agents:write`, `knowledge:read`, `evaluation:write`, etc.
- [ ] `require_permission("agents:write")` FastAPI dependency — checks role assignments for current user
- [ ] Replace hardcoded role checks in routes with permission checks
- [ ] Seed built-in roles on org creation
- [ ] API endpoints: `GET/POST/PATCH/DELETE /roles`, `POST/DELETE /members/{id}/roles`
- [ ] Portal UI — roles management page in org settings: create custom roles, assign to members

**Key files:**
```
apex/src/apex/models/role.py
apex/src/apex/repositories/role_repository.py
apex/src/apex/api/dependencies.py          ← add require_permission
apex/src/apex/api/v1/routes/roles.py
portal/src/app/(dashboard)/settings/roles/
```

---

## 3.4 PII redaction

**What:** Detect and redact personal identifiable information in conversations before it reaches the LLM (input) or the user (output). Required for HIPAA and GDPR compliance.

### Community vs. Enterprise split
- **Community:** input length limits and pattern-based injection detection (Phase 1.2)
- **Enterprise (this phase):** PII detection and redaction — both regex-based and LLM-assisted

### PII categories to detect
- Email addresses
- Phone numbers (international patterns)
- Credit card numbers (Luhn check)
- SSN / national ID patterns
- Names (LLM-based, regex is insufficient)
- Addresses (LLM-based)
- Custom patterns (org-configurable regex)

### Tasks

- [ ] `PiiDetector` service — two modes:
  - **Fast (regex):** detect email, phone, card numbers, SSN in O(n) time
  - **Accurate (LLM):** send text to a cheap model (e.g. haiku/flash) for named entity recognition
- [ ] `PiiRedactor` — replace detected spans with `[REDACTED:EMAIL]`, `[REDACTED:PHONE]`, etc. or completely redact
- [ ] Per-agent PII config:
  - `pii_input_action`: `off` | `redact` | `block`
  - `pii_output_action`: `off` | `redact` | `block`
  - `pii_categories`: list of enabled categories
  - `custom_patterns`: list of regex strings
- [ ] Redaction audit trail — log that redaction occurred (count of redactions, categories) without storing what was redacted
- [ ] Wire into `chat_service.py` — pre-LLM input redaction, post-LLM output redaction
- [ ] Portal UI — PII settings tab in agent editor

---

## 3.5 Usage quotas & cost caps

**What:** Per-**org** monthly limits on token usage and request count. Prevents runaway LLM spend in multi-tenant deployments and is required for SaaS billing metering.

> **Two levels, complementary.** [Phase 1.5](PHASE_1_5_RUNTIME_EXPOSURE.md#154-per-agent-perimeter-rate-limit--cost-cap)
> adds **per-agent** rate limits + cost caps (the perimeter for a single external product).
> This section adds the **per-org** quota on top (the tenant-wide ceiling for billing /
> runaway protection). Both increment the same Redis counters in `chat_service.py`; reuse
> the per-agent accounting from 1.5 and aggregate to the org here.

### Tasks

- [ ] `OrgQuota` model — `org_id`, `monthly_token_limit`, `monthly_request_limit`, `alert_threshold_pct` (default 80)
- [ ] Quota tracker in Redis — `quota:{org_id}:{year_month}:tokens` and `quota:{org_id}:{year_month}:requests` as counters with TTL = end of month
- [ ] Increment counters in `chat_service.py` after each successful response
- [ ] Quota check in `chat_service.py` — before processing, check if quota exceeded. Return 429 with `"message": "Monthly usage quota reached"` and `"quota_reset_at": "2026-07-01T00:00:00Z"`
- [ ] Alert at threshold: fire `quota.threshold_reached` webhook event at 80% and 100%
- [ ] `GET /orgs/quota` endpoint — current usage vs. limits
- [ ] Portal UI — usage chart in org settings: current month tokens/requests vs. quota, with alert threshold marker
- [ ] Admin endpoint to set quotas per org (enterprise admin only)

---

## 3.6 Conversation retention policies

**What:** Automatic deletion of old data. Required for GDPR (right to erasure), HIPAA (data minimisation), and internal data governance policies.

### Tasks

- [ ] `RetentionPolicy` model — `org_id`, `retain_conversations_days`, `retain_audit_logs_days`, `retain_eval_scores_days`, enabled
- [ ] Retention worker — daily cron job (can run inside eval worker or as separate process):
  - Delete `SavedConversation` records older than policy
  - Delete `ChatEvent` records older than policy
  - Delete `AuditLog` records older than policy (if permitted — some regulations require minimum retention)
  - Delete Redis conversation keys older than policy (scan + delete)
- [ ] Portal UI — retention settings page in org settings

---

## 3.7 Agent versioning & rollback

**What:** Snapshot agent config before every change. Roll back if a prompt change breaks production.

### Tasks

- [ ] `AgentVersion` model — `agent_id`, `version_number` (auto-increment per agent), `created_by_user_id`, config snapshot JSONB (system_prompt, tools list, knowledge_base_id, model_ref_id, guardrail_config)
- [ ] Auto-create version on every `PATCH /agents/{id}` — before applying the update, snapshot the current state
- [ ] `GET /agents/{id}/versions` — list versions (newest first)
- [ ] `GET /agents/{id}/versions/{version}` — get specific version config
- [ ] `POST /agents/{id}/versions/{version}/restore` — restore agent to that snapshot (creates a new version entry recording the restore)
- [ ] Portal UI — version history drawer on agent detail page: list of versions with timestamp + user, diff view between versions, restore button

---

## 3.8 Fine-tuning data export

**What:** Export labeled conversations in a format suitable for fine-tuning external models. Apex's eval scores become the signal for what good and bad looks like.

### Export formats
- OpenAI fine-tuning JSONL (`{"messages": [...]}`)
- Anthropic fine-tuning format
- Generic CSV (conversation + score + label)

### Tasks

- [ ] `POST /evaluation/export` endpoint (enterprise only):
  - Filters: `agent_id`, `date_range`, `min_human_score`, `min_judge_score`, `format`
  - Streams JSONL response (chunked transfer)
  - Joins `EvaluationScore` + `SavedConversation` for message content + scores
- [ ] Portal UI — export button in evaluation page header:
  - Filter panel: agent, date range, min score, format selector
  - Download button triggers the export stream
