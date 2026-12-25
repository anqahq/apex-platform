> Historical: Conduit was replaced by the Apex AgentRuntime (LangGraph) in E3, see docs/planning/rebuild/E3_AGENT_RUNTIME.md.

# Implementation Plan — MVP

*Last updated: 2026-03-09*
*Reference: MVP_DESIGN.md for decisions and rationale*

---

## Overview

Four phases. Each phase is independently shippable and leaves the system in a working state.

```
Phase 1 — Foundation & Cleanup         (hide non-MVP, fix infra defaults)
Phase 2 — LLM Provider Expansion       (Ollama, custom endpoints, Azure)
Phase 3 — Role-Based Experience        (consumer view, admin flow)
Phase 4 — Multi-Knowledge & Polish     (agent ↔ multiple KBs, onboarding)
```

---

## Phase 1 — Foundation & Cleanup

**Goal**: Strip the UI to MVP scope, make Redis optional, document the "bring your own DB" setup.

No new features. Make what exists cleaner and easier to self-host.

### 1.1 — Hide non-MVP UI (portal)

Hide from sidebar navigation:
- Evaluation
- Fine-tuning
- Experiments
- Monitoring
- Playbooks
- Schemas

Implementation: add a feature flag config or simply comment out nav entries. Keep all routes and backend code — just not linked from the UI. This takes 30 minutes.

Files to change:
- `portal/src/components/layout/Sidebar.tsx` (or equivalent nav component)

### 1.2 — Make Redis optional (apex)

Add `CONVERSATION_STATE_BACKEND` environment variable.

**`memory` mode**: store conversation state in a dict in the process. Simple, no dependencies.
**`redis` mode**: existing behavior, unchanged.

Files to change:
- `apex/src/apex/core/config.py` — add `CONVERSATION_STATE_BACKEND` setting
- `apex/src/apex/storage/conversation_state_store.py` — add in-memory implementation
- `apex/src/apex/api/main.py` — wire up correct backend based on config

Also update `docker-compose.yml`: make Redis service optional / clearly marked as only needed for `redis` mode.

### 1.3 — "Bring your own DB" documentation & config cleanup

- Update `.env.example` to clearly document `DATABASE_URL` as the primary config
- Remove any hardcoded DB defaults that assume a bundled Postgres
- Add a `docker-compose.external-db.yml` example that shows pointing at an external database
- Update README / dev docs to explain the setup

### 1.4 — Default provider config documentation

Document in README that pgvector must be enabled on their Postgres:
```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

Migrations already handle the rest.

**Deliverable**: A working system that an org can self-host with just Postgres+pgvector and no Redis.

**Status**: Complete — sidebar hides non-MVP items; optional conversation Redis is implemented; root `README.md` documents BYO Postgres, `CREATE EXTENSION vector`, and Redis; `.env.example` centers `DATABASE_URL`; `docker-compose.external-db.yml` runs Apex + portal + Redis + eval worker against an external database. Docker Compose defaults `CONVERSATION_STATE_BACKEND=redis` so evaluation save/enqueue works without extra setup; `memory` remains available for single-process use.

---

## Phase 2 — LLM Provider Expansion

**Goal**: Make self-hosted LLMs (Ollama, vLLM, etc.) first-class. Add Azure OpenAI.

Two provider categories:
- **Named vendors** (OpenAI, Anthropic, Groq, Azure OpenAI) — each has its own SDK or auth flow
- **One generic OpenAI-compatible provider** — covers any server that speaks the OpenAI API format, whether local (Ollama) or remote (vLLM, LM Studio, etc.)

No separate Ollama provider class. The generic provider handles it with a `base_url`.

### 2.1 — Generic OpenAI-compatible provider (conduit)

A single provider that accepts a `base_url` and optional `api_key`. Covers all OpenAI-compatible servers:
- Ollama (`http://localhost:11434/v1`, no key)
- vLLM (`http://their-server:8000/v1`)
- LM Studio (`http://localhost:1234/v1`)
- LocalAI, Hugging Face TGI, and any future compatible server

Files to change:
- `conduit/src/conduit/providers/openai_compatible.py` — new provider with configurable `base_url` and optional `api_key`
- `conduit/src/conduit/__init__.py` — export `OpenAICompatibleChat`

**Status:** Done — `OpenAICompatibleModel` requires `base_url` + `model`, optional `api_key`, default timeout 120s; root package exports `OpenAICompatibleModel` / `OpenAICompatibleChat`; Apex `openai_compatible` connections use this class; tests in `conduit/tests/unit/test_openai_compatible_provider.py`. No separate Ollama Conduit class (Ollama uses this API via URL).

### 2.2 — Azure OpenAI provider (conduit)

Azure chat completions over HTTPS (`azure_endpoint`, deployment name in path, `api-version` query, `api-key` header).

Files to change:
- `conduit/src/conduit/providers/azure_openai.py`
- `conduit/src/conduit/__init__.py`

**Status:** Done — `AzureOpenAIModel` uses deployment URL + `api-key` header; request body omits `model` (deployment is in path); errors report `provider=azure_openai`; root exports `AzureOpenAIModel` / `AzureOpenAIChat`; tests in `conduit/tests/integration/test_azure_openai.py`.

### 2.3 — Connection UI (portal + apex)

Update the "Add Connection" form to support new provider types. The UI shows named options for discoverability — Ollama pre-fills the URL and hides the API key field, but maps to the same `openai_compatible` provider type in the backend.

Provider options:
- OpenAI (already exists)
- Anthropic (already exists)
- Groq (already exists)
- Azure OpenAI (endpoint, API key, deployment name, API version)
- Ollama (URL pre-filled to `http://localhost:11434/v1`, no API key) → `openai_compatible`
- Custom OpenAI-compatible (URL + optional API key) → `openai_compatible`

Files to change:
- `apex/src/apex/models/connection.py` — add `openai_compatible` and `azure_openai` enum values
- `apex/src/apex/api/v1/schemas/` — update connection schemas
- `portal/src/components/connections/` — update connection form UI
- `portal/src/lib/api/` — update connection API client types

**Status:** Done — Connections page uses a single **Provider** control; Ollama and custom self-hosted map to `connection_type=openai_compatible` + `provider=openai_compatible` with `config.source` for edit labels; vendors + Azure use `vendor_api`; validation for required URLs; Combobox supports `disabled`. Legacy `provider=ollama` rows still work in chat (OpenAICompatibleModel).

### 2.4 — Conduit wiring in apex chat service

Update `apex/src/apex/services/chat_service.py` to instantiate the correct conduit provider based on the connection's provider type.

**Status:** Done — `chat_service._create_model` covers vendors, `openai_compatible`, `azure_openai`, legacy `ollama`. Evaluation **judge** (`judge.py`) now builds the same provider set from `judge_config_snapshot`; snapshots include `api_version` for Azure via `_build_judge_snapshot_from_model_ref`.

**Deliverable**: An org running Ollama locally or any OpenAI-compatible server remotely can connect it to Apex without any code changes — just a URL.

---

## Phase 3 — Role-Based Experience

**Goal**: Consumer sees only chat. Admin gets the full dashboard. Clean separation.

### 3.1 — Role-based routing (portal)

On login, check the user's role and redirect accordingly:
- `org_admin` → `/dashboard` (full sidebar)
- `end_user` → `/chat` (no sidebar, just chat)

Also add route guards: if a `end_user` manually navigates to `/knowledge` or `/agents`, redirect to `/chat`.

Files to change:
- `portal/src/providers/AuthProvider.tsx` (or equivalent) — add redirect logic post-login
- `portal/src/app/(dashboard)/layout.tsx` — add role check / redirect guard
- `portal/src/lib/store/auth.ts` — expose role in auth store

### 3.2 — Consumer chat page

A dedicated, clean chat page for employees. Differences from the existing "Test Agent" page:
- No agent selector — uses the org's default agent automatically
- No system prompt / debug info visible
- Clean, focused UI: just the conversation and an input box
- Shows the agent's name and description (configured by admin)

Files to create / change:
- `portal/src/app/chat/page.tsx` — new consumer chat page (or repurpose existing)
- `portal/src/components/chat/ConsumerChat.tsx` — clean consumer chat component

### 3.3 — Default agent per org (apex)

For the consumer experience to work, the org needs a "default agent" concept — the one the consumer chat connects to.

Two options:
- **Simple**: mark one agent as `is_default: true` per org — admin sets this in agent settings
- **Flexible**: consumer chat always uses the most recently updated agent

Recommendation: start with `is_default` flag. Admin picks which agent their employees talk to.

Files to change:
- `apex/src/apex/models/agent.py` — add `is_default: bool` field
- `apex/src/apex/api/v1/routes/agents.py` — add endpoint to set default agent
- Migration for the new column

### 3.4 — Consumer invite flow

Admin can invite employees by email. Invited user gets `end_user` role automatically.

This may already be partially implemented — check existing user/org registration flow. If not, add:
- `POST /api/v1/organizations/{id}/invite` — creates pending invite
- Simple invite email (or just a shareable link for MVP)
- Invited user registers and is automatically assigned to the org as `end_user`

**Deliverable**: Admin configures everything. Employee visits the app, logs in, sees only chat.

---

## Phase 4 — Multi-Knowledge & Polish

**Goal**: Make the assistant genuinely useful by allowing multiple knowledge bases per agent and smoothing the admin setup experience.

### 4.1 — Multiple knowledge bases per agent

Currently: one agent → one knowledge base (verify this first).

For the employee assistant use case, an org wants one agent that knows about HR policy, IT docs, and shipping policy — all separate knowledge bases.

Schema change:
- `agent_knowledge_base` join table (many-to-many) if not already present
- Update RAG tool service to query across all attached knowledge bases

Files to change:
- `apex/src/apex/models/` — new join table or update existing relationship
- `apex/src/apex/services/rag_tool_service.py` — support multiple KBs
- `apex/src/apex/services/chat_service.py` — retrieval across multiple KBs
- `portal/src/components/agents/` — update agent form to attach multiple KBs
- New Alembic migration

### 4.2 — Admin onboarding wizard (portal)

A guided setup flow for new admins — walks them through the 5 steps in order:

```
Step 1: Connect your LLM
Step 2: Upload your documents
Step 3: Name your assistant
Step 4: Configure the assistant
Step 5: Invite your team
```

Shows progress, prevents skipping steps that depend on earlier ones (e.g., can't create agent without a model connection).

This is a significant UX investment but dramatically reduces time-to-value for new orgs.

Files to create:
- `portal/src/app/(dashboard)/setup/page.tsx`
- `portal/src/components/setup/OnboardingWizard.tsx`

### 4.3 — Document processing status UI

When an admin uploads a large document, processing (parsing, chunking, embedding) takes time. Add a visible status indicator:
- Uploading → Processing → Ready
- Error states with clear messages

This already exists partially in the backend (`document.status` field). Wire it to the frontend with polling or websocket.

### 4.4 — API endpoint RAG tools

Allow admins to define tools that call their internal APIs (e.g., employee lookup, order status). Agent can use these alongside document retrieval.

This exists in the data model (`Tool` with input/output schema). The UI for creating API tools may need polish.

**Deliverable**: A complete, polished MVP ready for early adopters.

---

## What We're Not Building (MVP)

Explicitly out of scope to avoid scope creep:

- Evaluation / LLM-as-judge UI (backend stays, UI hidden)
- Fine-tuning
- A/B experimentation
- Monitoring dashboard
- Guardrails / safety filters
- Background triggers / automation
- Slack / email / SMS integrations
- Production hardening (rate limiting, audit logs, advanced RBAC)

---

## Open Questions (resolve before Phase 3)

1. **Multi-KB per agent**: does the current schema support it? Check `agent.py` and RAG service before starting Phase 3 to know if Phase 4.1 needs to move earlier.

2. **Invite flow**: does any user invitation mechanism exist? Check auth routes and user creation flow.

3. **Redis for eval queue**: evaluation job queue also uses Redis. Since eval is hidden for MVP, this is fine — but document that re-enabling eval requires Redis.

4. **File storage**: where are uploaded documents stored? Local filesystem in Docker volume? An S3-compatible store? This affects how orgs back up their files and should be documented clearly.
