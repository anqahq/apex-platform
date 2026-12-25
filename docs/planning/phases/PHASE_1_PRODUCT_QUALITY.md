> Historical: Conduit was replaced by the Apex AgentRuntime (LangGraph) in E3, see docs/planning/rebuild/E3_AGENT_RUNTIME.md.

# Phase 1 — Product Quality & Hardening

**Goal:** Complete the community product and make it safe for real users.
**Estimated effort:** 3–4 weeks
**Blocks:** GitHub launch (1.3), first enterprise sales (1.2), cloud SaaS (1.3)

---

## 1.1 Self-querying RAG

**What:** Before the vector search, use an LLM to extract metadata filters from the user query. Combined with vector similarity, this gives much more precise retrieval — especially for knowledge bases with many documents across different categories, dates, or departments.

**Why now:** This is a direct quality improvement for every RAG-based agent. It's also a meaningful differentiator vs. simpler RAG implementations.

**Prerequisite:** `VectorEmbedding.metadata` JSONB field already exists in the schema.

### Tasks

- [ ] **Query parser step** in `apex/src/apex/ml/rag/retriever.py`
  - Before vector search, call a lightweight LLM prompt to extract structured metadata from the user query
  - Return `{"filters": {"department": "IT", "year": "2025"}, "query": "cleaned query text"}`
  - Fall back to unfiltered search if LLM extraction fails or returns empty filters

- [ ] **Filtered similarity search** in `apex/src/apex/storage/vector_store.py`
  - Add `metadata_filters: dict | None` parameter to the search method
  - Apply as pgvector `WHERE metadata @> '{"key": "value"}'::jsonb` conditions alongside the `<=>` distance operator

- [ ] **RAGChain update** in `conduit/src/conduit/rag.py`
  - Accept optional `pre_filters` dict passed through to the retriever

- [ ] **Wire into rag_tool_service** in `apex/src/apex/services/rag_tool_service.py`
  - When `self_querying_enabled` is true on the agent, run the query parser before retrieval

- [ ] **Agent setting toggle** in portal agent editor
  - Add "Enable metadata-aware retrieval" toggle with a short description
  - Only show if the agent has a knowledge base attached

**Key files:**
```
apex/src/apex/ml/rag/retriever.py
apex/src/apex/storage/vector_store.py
conduit/src/conduit/rag.py
apex/src/apex/services/rag_tool_service.py
apex/src/apex/models/agent.py          ← add self_querying_enabled bool field + migration
portal/src/app/(dashboard)/agents/[id]/edit/
```

---

## 1.2 Guardrails — community tier

**What:** Basic safety checks in the agent request/response path. Implemented as interceptors in the conduit chain, configurable per agent.

**Why gate the advanced tier:** Community gets pattern-based detection (fast, free). Enterprise gets LLM-based detection (more accurate, costs tokens, requires judgment calls about what constitutes PII or policy violation).

### Input guardrails (before LLM sees the message)

- [ ] **Prompt injection detection** — pattern-based:
  - Blocklist of common injection strings: "ignore previous instructions", "you are now", "disregard", "forget everything", "new persona", "DAN", etc.
  - Return a canned refusal response if triggered, log the attempt
  - Configurable: off / warn / block

- [ ] **Off-topic detection** — LLM-based (community gets a simple version):
  - Agent has an optional `allowed_topics` field (free text description of what the agent should discuss)
  - A cheap LLM call classifies whether the user query is on-topic
  - Community: binary yes/no. Enterprise: confidence score + custom refusal message

- [ ] **Max input length enforcement**
  - Configurable per agent (default: 4000 chars)
  - Return 400 with a clear error message

### Output guardrails (before response reaches the user)

- [ ] **Confidence signal detection**
  - Scan response for uncertainty markers: "I'm not sure", "I don't know", "I cannot find", "I don't have information about"
  - If detected, append a flag in the API response: `"low_confidence": true`
  - Portal test agent shows a visual indicator when this flag is set

- [ ] **Max output length enforcement**
  - Truncate or reject responses that exceed the configured limit

### Implementation

- [ ] Create `conduit/src/conduit/interceptors/guardrails.py`
  - `InputGuardrail` class: `async def check(message: str, config: GuardrailConfig) -> GuardrailResult`
  - `OutputGuardrail` class: `async def check(response: str, config: GuardrailConfig) -> GuardrailResult`
  - `GuardrailResult`: `passed: bool`, `reason: str | None`, `modified_output: str | None`

- [ ] Add `guardrail_config` JSONB to `Agent` model + migration:
  ```json
  {
    "prompt_injection": {"enabled": true, "action": "block"},
    "off_topic": {"enabled": false, "topics": "HR policy questions"},
    "max_input_chars": 4000,
    "max_output_chars": 8000,
    "confidence_signal": {"enabled": true}
  }
  ```

- [ ] Wire into `chat_service.py`:
  - Pre-LLM: run input guardrails, return early if blocked
  - Post-LLM: run output guardrails, annotate response

- [ ] Add `guardrails` tab in agent settings UI — toggle each check, configure thresholds

**Key files:**
```
conduit/src/conduit/interceptors/guardrails.py    ← new
apex/src/apex/models/agent.py                     ← add guardrail_config field
apex/src/apex/services/chat_service.py            ← wire guardrails
portal/src/app/(dashboard)/agents/[id]/edit/      ← guardrail settings tab
```

---

## 1.3 Production hardening

**What:** The minimum required before real users touch the system. None of this is visible as a feature but all of it matters for reliability and security.

### Auth hardening

- [x] **Short-lived access tokens** — JWT `exp` reduced to 15 minutes (`config.py`)
- [x] **Refresh token rotation** — `apx_rt_` prefixed token, sha256 hash in Redis (7-day TTL). `POST /auth/token/refresh` rotates: deletes old hash, issues new pair.
- [x] **Logout** — `POST /auth/logout` accepts refresh token body, revokes hash from Redis
- [x] **Brute force protection** — Redis counter per email; 429 after 10 failures, 15-min lockout, reset on success

### Rate limiting

- [x] Redis-based custom fixed-window rate limiter (`apex/api/rate_limit.py`) — no new library
- [x] Chat endpoint: 60 requests/minute per user
- [x] Auth endpoints (login + register): 10 requests/minute per IP
- [x] Document upload: 20 uploads/minute per org
- [x] Returns `429 Too Many Requests` with `Retry-After` header

### Input validation

- [x] Max document size: 50MB (`MAX_UPLOAD_SIZE_MB` config, checked after read → 413)
- [x] Allowed document MIME types: pdf, txt, md, docx — others rejected with 415
- [x] Max chat message length: 8000 characters (`max_length` on `ChatRequest.message`)
- [x] Sanitize filenames on upload (`os.path.basename` + non-word char strip)

### Health & observability

- [x] `GET /health` endpoint — returns `{"status": "ok", "db": "ok", "redis": "ok"}`, checks both connections
- [x] `GET /ready` endpoint — returns 200 only when the app has finished startup (embedding model loaded, DB migrated)
- [x] Structured JSON logging — `JsonFormatter` in prod (`debug=False`), human-readable text in dev
- [x] Strip `error_type` from 500 responses when `DEBUG=false`

### Graceful shutdown

- [x] Handle `SIGTERM` — stop accepting new requests, wait for in-flight requests to complete (max 30s), then exit
- [x] Eval worker: on `SIGTERM`, finish current job before exiting (don't leave runs in `running` state)

**Key files:**
```
apex/src/apex/api/main.py
apex/src/apex/api/v1/routes/auth.py
apex/src/apex/core/config.py
apex/src/apex/core/security.py
```

---

## 1.4 Background triggers

**What:** Let agents run on a schedule (daily digest, weekly report) or be triggered by an external event without an HTTP request from a user.

### Tasks

- [x] `AgentSchedule` model:
  - `agent_id`, `org_id`
  - `cron_expression` (e.g. `"0 9 * * 1"` = every Monday 9am)
  - `trigger_payload` JSONB — message to send to the agent
  - `enabled: bool`
  - `last_run_at`, `next_run_at`

- [x] Migration for `agent_schedules` table

- [x] Schedule worker (`apex/src/apex/schedule_worker.py`) — separate process:
  - 30-second async poll loop (same pattern as eval worker, SIGTERM-safe)
  - `croniter` for next-run calculation — no scheduler framework needed
  - Stamps `next_run_at` before firing so crashes don't cause immediate re-fire

- [x] CRUD endpoints: `GET/POST/PATCH/DELETE /agents/{id}/schedules`

- [x] Portal: Schedules card on agent edit page — list, enable/disable, delete, inline create form with next/last run times

**Key files:**
```
apex/src/apex/models/schedule.py              ← new model
apex/src/apex/repositories/schedule_repository.py
apex/src/apex/services/schedule_service.py
apex/src/apex/api/v1/routes/schedules.py
apex/src/apex/schedule_worker.py
portal/src/app/(dashboard)/agents/[id]/       ← schedules tab
```





### GuardRails Enhancement

The Provider Contract

  The foundation is a single async protocol every provider implements:

  GuardrailProvider(Protocol):
      name: str                    # "lakera", "pattern", "noop", "perspective"
      supported_checks: set[str]   # {"injection"}, {"toxicity"}, {"injection", "toxicity"}

      async def check(
          self,
          text: str,
          check_type: str,         # "injection" | "toxicity" | "off_topic" | "confidence"
          config: CheckConfig,     # threshold, action, extra params
      ) -> GuardrailResult

      def with_connection(self, conn: Connection) -> GuardrailProvider

  with_connection is key — it returns a configured copy of the provider with credentials injected. The base instance in the
  registry is credential-free. You only hydrate it at call time when you know the org.

  GuardrailResult stays simple: passed, reason, low_confidence, modified_output. Same as now.

  ---
  The Registry
  
  A singleton, loaded at app startup in main.py alongside the embedding model:

  ProviderRegistry:
      _providers: dict[str, GuardrailProvider]

      register(provider: GuardrailProvider)
      get(name: str) -> GuardrailProvider | None
      get_for_check(check_type: str) -> list[GuardrailProvider]  # all that support it

  Providers self-register — the registry doesn't know about them directly. At startup, apex explicitly registers whatever is
  configured:

  registry.register(PatternProvider())   # always registered, zero cost
  registry.register(NoopProvider())      # always registered, explicitly "do nothing"
  # optional, based on env/config:
  if settings.lakera_enabled:
      registry.register(LakeraProvider())

  This means community deployments with no env vars set get only pattern and noop. No model loads, no RAM used.

  ---
  How Agent Config Maps to Provider Resolution

  The guardrail_config JSONB shifts shape to reflect the provider pattern:

  {
    "checks": {
      "injection":  { "enabled": true,  "provider": "lakera",   "action": "block", "threshold": 0.7 },
      "toxicity":   { "enabled": true,  "provider": "pattern",  "threshold": 0.8 },
      "off_topic":  { "enabled": false, "provider": "llm",      "topics": "HR questions" },
      "confidence": { "enabled": true,  "provider": "pattern" }
    },
    "max_input_chars": 4000,
    "max_output_chars": 8000
  }

  provider: null or missing → falls back to "pattern". provider: "noop" → explicitly disabled for that check. This
  distinction matters — null means "use whatever default exists", noop means "I know what I'm doing, skip this".

  ---
  The GuardrailService

  Lives in apex/services/guardrail_service.py. Depends on the registry and the connection repo:

  GuardrailService:
      registry: ProviderRegistry
      connection_repo: ConnectionRepository   # to fetch org-level provider credentials

      async def check_input(message, agent, org_id) -> GuardrailResult
      async def check_output(response, agent, org_id) -> GuardrailResult

      async def _resolve(check_type, provider_name, org_id) -> GuardrailProvider

  _resolve is the core of the pattern:

  1. Look up provider_name in the registry
  2. If provider.needs_credentials → fetch the matching connection from the DB (connection_type="guardrail",
  provider=provider_name, org_id=org_id)
  3. Return provider.with_connection(conn)
  4. If provider not found in registry → fall back to PatternProvider or NoopProvider depending on whether patterns are
  enabled

  The service never knows what Lakera is. It just calls provider.check().

  check_input runs checks sequentially and short-circuits on first failure — no point running toxicity if injection already
  blocked it. check_output runs all output checks and aggregates (truncation + confidence signal can both apply to the same
  response).

  ---
  Where Credentials Live

  Reuse the existing connections table — no new table needed. A Lakera connection looks exactly like an OpenAI connection:

  name:             "Lakera Production"
  connection_type:  "guardrail"
  provider:         "lakera"
  Reuse the existing connections table — no new table needed. A Lakera connection looks exactly like an OpenAI connection:
      async def check_output(response, agent, org_id) -> GuardrailResult

      async def _resolve(check_type, provider_name, org_id) -> GuardrailProvider

  _resolve is the core of the pattern:

  1. Look up provider_name in the registry
  2. If provider.needs_credentials → fetch the matching connection from the DB (connection_type="guardrail",
  provider=provider_name, org_id=org_id)
  3. Return provider.with_connection(conn)
  4. If provider not found in registry → fall back to PatternProvider or NoopProvider depending on whether patterns are
  enabled

  The service never knows what Lakera is. It just calls provider.check().

  check_input runs checks sequentially and short-circuits on first failure — no point running toxicity if injection already
  blocked it. check_output runs all output checks and aggregates (truncation + confidence signal can both apply to the same
  response).

  ---
  Where Credentials Live

  Reuse the existing connections table — no new table needed. A Lakera connection looks exactly like an OpenAI connection:

  name:             "Lakera Production"
  connection_type:  "guardrail"
  provider:         "lakera"
  api_key_env_var:  "LAKERA_API_KEY"
  base_url:         null
  organization_id:  <org>

  The ConnectionRepository gets a new query: get_guardrail_connection(org_id, provider_name). The _resolve method calls this
  only when the provider declares needs_credentials = True. Pattern and Noop never need credentials.

  ---
  File Structure

  apex/src/apex/
  ├── guardrails/
  │   ├── __init__.py
  │   ├── base.py              ← GuardrailProvider Protocol, GuardrailResult, CheckConfig
  │   ├── registry.py          ← ProviderRegistry singleton
  │   └── providers/
  │       ├── noop.py          ← NoopProvider       (explicit skip)
  │       ├── pattern.py       ← PatternProvider    (free string checks, always available)
  │       ├── lakera.py        ← LakeraProvider     (HTTP, needs credentials)
  │       └── perspective.py   ← PerspectiveProvider (HTTP, needs credentials)
  │
  ├── services/
  │   └── guardrail_service.py ← GuardrailService (orchestrator)

  ---
  How It Plugs Into chat_service.py

  ChatService gets guardrail_service: GuardrailService | None as a constructor argument (same optional pattern as
  chat_event_repo). If it's None, guardrails are skipped entirely — useful for internal callers and tests.

  # before LLM call
  if self.guardrail_service and agent.guardrail_config:
      result = await self.guardrail_service.check_input(message, agent, org_id)
      if not result.passed:
          raise ValueError(result.reason)

  # after LLM call
  if self.guardrail_service and agent.guardrail_config:
      result = await self.guardrail_service.check_output(response, agent, org_id)
      response = result.modified_output or response
      low_confidence = result.low_confidence

  GuardrailService is constructed in the chat route's get_chat_service dependency, same as RAGToolService. It receives
  app.state.guardrail_registry.

  ---
  Key Trade-offs

  Sequential vs parallel checks — running injection then toxicity sequentially is simpler and short-circuits early. Running
  them in parallel with asyncio.gather is faster but you lose the short-circuit. For HTTP providers (Lakera + Perspective on
  the same message) parallel makes sense. For local pattern checks sequential is fine since they're microseconds. The service
  could do both: group by provider type, run HTTP providers in parallel, pattern checks inline.

  Registry as app.state vs module-level singleton — module-level is simpler but makes testing harder (you'd need to mutate
  global state). app.state.guardrail_registry is explicit, testable, and follows the same pattern as vector_store and
  embedding_service already on app state.

  Per-check providers vs per-provider checks — the design above lets Lakera register for both injection and toxicity in one
  call. The alternative is one provider per check type, which is simpler but means one HTTP call to Lakera for injection and
  another for toxicity. Lakera's actual API handles both in one call, so the unified provider model better matches real
  provider APIs.

  Credential caching — _resolve currently hits the DB on every chat request to fetch the connection. This should be cached
  (in-memory with a short TTL, or on app.state) since provider credentials rarely change. The connection repo could cache by
  (org_id, provider_name).