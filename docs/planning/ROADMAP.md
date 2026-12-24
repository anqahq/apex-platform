# Apex Platform Roadmap

*What Apex can uniquely own in the AI assistant value chain — beyond fine-tuning.*

The core loop everything below serves:

```
Deploy agent → Users interact → Collect data → Measure quality → Improve → Repeat
```

---

## Priority Order

```
1. Consumer Experience      ✅ built
2. Evaluation Loop          ✅ built (batch evals, trends, regression testing/test suites)
3. Monitoring               ✅ built (token usage, latency, tool stats, error rates)
4. RAG Quality              ✅ built (self-querying RAG, Phase 1.1)
5. Guardrails               ✅ built (provider registry, Phase 1.2)
6. External Runtime         ← put agents in front of real (non-employee) users; one org, many agents, many products (Phase 1.5)
```

---

## 1. Consumer Experience (Phase 3)

**Status:** Built.

This is the go-to-market piece. Without it, Apex is a tool only admins touch. With it, it becomes something employees use daily — generating the real conversation data that feeds back into evaluation and improvement.

### What's built

- **Role-based routing** — post-login, `org_admin` → `/dashboard`, `end_user` → `/chat` via `postAuthPathForRole`. Dashboard layout guards against `end_user` access with `isEndUserRole` redirect.
- **Consumer chat page** — `portal/src/app/chat/page.tsx` + `ConsumerChat` component (222 lines). Clean UI: agent name, conversation, input box. Fetches the org's default agent automatically.
- **Default agent per org** — `is_default: bool` on the `Agent` model. Set-default endpoint on `agents.py`.
- **Invite flow** — `POST /auth/invite` creates an `end_user` member and returns an invite token. `POST /auth/accept-invite` registers the user and redirects to `/chat`.

### Files involved

```
portal/src/app/chat/page.tsx                  ← consumer chat page
portal/src/components/chat/ConsumerChat.tsx   ← consumer chat component
portal/src/lib/auth/roles.ts                  ← postAuthPathForRole, isEndUserRole
portal/src/app/(dashboard)/layout.tsx         ← role guard (redirects end_user → /chat)
apex/src/apex/api/v1/routes/agents.py         ← set-default endpoint
apex/src/apex/api/v1/routes/auth.py           ← invite + accept-invite endpoints
```

### Why Apex owns this

No external tool connects role management, agent config, and the chat interface in one place. Apex controls the full stack from invite to conversation.

---

## 2. Monitoring & Observability

**Status:** Built.

Apex is already in the critical path of every chat request — it can instrument everything without touching the LLM or the client.

### What to capture

- **Token usage and cost** per agent, per conversation, per org
- **Tool call metrics** — which tools are invoked, how often, success/failure rate
- **Latency breakdown** — retrieval time, LLM call time, tool execution time, total response time
- **Error rates** — failed tool calls, LLM errors, retrieval failures, by agent and over time

### What to show in the UI

- Dashboard with time-series charts (cost over time, request volume, error rate)
- Per-agent breakdown
- Per-tool usage table
- Slow/failing conversation drill-down

### Files involved

```
apex/src/apex/models/         ← new Metric / Event model (or use existing conversation logs)
apex/src/apex/services/chat_service.py  ← instrument calls and record metrics
apex/src/apex/api/v1/routes/monitoring.py  ← metrics endpoints
portal/src/app/(dashboard)/monitoring/   ← monitoring page (currently placeholder)
```

### Why Apex owns this

It sits between the user and the LLM. It already handles every request. No other tool has the context to correlate retrieval performance with conversation quality and cost.

---

## 3. Evaluation Loop

**Status:** Core system built. The loop isn't fully closed yet — scoring works, but scores aren't yet used to catch regressions or surface patterns.

The existing eval system scores individual conversations. The next step is using those scores systematically to catch regressions and identify patterns.

### What's built

- **Judge configs** — CRUD (`EvaluationJudgeConfig`): name, prompt template, rubric, model ref. Snapshot stored on run at creation time so config changes don't affect past runs.
- **Saved conversations** — save a Redis conversation to DB as a message snapshot (`SavedConversation`). Listed, retrieved, deleted via API.
- **Evaluation runs** — create a run (`EvaluationRun`) with `scope_type` single | batch | conversation, enqueue to Redis worker, track status (pending → running → completed | failed).
- **Scores** — worker scores each turn and persists `EvaluationScore` with per-dimension scores + raw judge output.
- **Human review** — `POST /runs/{id}/scores/{id}/human` records a human score + comment + reviewed_at timestamp.
- **Run filtering** — list runs by status, date range, with score counts.
- **Portal pages** — `/evaluation` (run list) and `/evaluation/[runId]` (run detail + scores + human review UI).

### What to add

- ~~**Batch / parallel evaluation**~~ ✅ — `asyncio.gather` + semaphore (`_JUDGE_CONCURRENCY=10`) for concurrent judge calls. Single shared `httpx.AsyncClient` per run (model created once in `execute_run`, passed via `run_judge(model=...)`). Batch item resolution also parallelized via `asyncio.gather` in `get_scope_items`.
- ~~**Score trends over time**~~ ✅ — `GET /evaluation/trends?days=N` aggregates completed run scores by (date, agent). Portal Trends tab with Recharts line chart, per-agent lines, 7/30/90-day selector.
- ~~**Regression testing**~~ ✅ — `TestSuite` model (name, agent, `saved_conversation_ids` JSONB) + `test_suite_id` FK on `EvaluationRun`. CRUD endpoints + `POST /{id}/run` (triggers batch eval) + `GET /{id}/runs` + `GET /{id}/compare?new_run_id=&baseline_run_id=`. Portal: Suites tab with create/run/compare UI, per-conversation delta table (▲/▼ with color).
- ~~**Weak spot clustering**~~ ✅ — `GET /evaluation/weak-spots?days=N&threshold=T` embeds low-scoring conversation texts (reuses `EmbeddingService`), runs KMeans (auto-k = min(n//5, 8)), returns clusters sorted by size. Portal: Weak Spots tab with cluster cards, threshold/window controls, expandable conversation previews.

### Files involved

```
apex/src/apex/worker.py                       ← add parallel job processing
apex/src/apex/services/evaluation_service.py  ← batch run support
apex/src/apex/api/v1/routes/evaluation.py     ← regression run endpoint
portal/src/app/(dashboard)/evaluation/        ← score trend charts, weak spot view
```

### Why Apex owns this

It holds the conversations, the judge configs, and the scores. It's the only place the full picture — query, retrieval, response, score — exists together.

---

## 4. RAG Quality

**Status:** Self-querying RAG built (Phase 1.1) — `QueryParser` + `self_querying_enabled` agent flag. Retrieval evaluation and chunk-strategy improvements still open.

Apex owns the full retrieval pipeline: document ingestion, embedding, vector search, context injection. Improvements here directly improve answer quality without touching the LLM.

### What to add

- **Self-querying RAG** — before the vector search, an LLM reads the user query and extracts structured metadata filters (e.g. `department: IT`, `year: 2025`). Combines those filters with similarity search for more precise retrieval.
  - Prerequisite: documents need metadata stored alongside embeddings (partially in place via `VectorEmbedding.metadata`).
  - Implementation: a query parser step in `KnowledgeBaseRetriever` before the similarity search.

- **Retrieval evaluation** — score retrieval separately from generation. Is the right chunk being found? Measure recall@k against a test set of known question-document pairs.

- **Chunk strategy improvements** — better document splitting by semantic boundary or section header rather than fixed token windows. More relevant context, less noise.

### Files involved

```
apex/src/apex/ml/rag/retriever.py             ← add metadata filter extraction step
apex/src/apex/storage/vector_store.py         ← support filtered similarity search
conduit/src/conduit/rag.py                    ← RAGChain accepts pre-filters
apex/src/apex/services/rag_tool_service.py    ← wire self-query into tool creation
```

### Why Apex owns this

No external tool touches your documents, embeddings, and query pipeline together. The full retrieval stack lives in Apex — it's the right place to improve it.

---

## 5. Guardrails

**Status:** Built (Phase 1.2) — provider registry (Pattern, Noop, Lakera, Perspective) + `GuardrailService`, per-agent `guardrail_config`, input/output checks in the chat path. Guardrails are enforced (not optional) on the public runtime path (Phase 1.5).

Apex intercepts every message between the user and the LLM. It's the natural place to apply safety and policy checks — and the only place that has both the user input and the agent response in context.

### Two layers

**Input guardrails** (before the LLM sees the message):
- Off-topic query detection — block questions outside the agent's intended scope
- Prompt injection detection — catch attempts to override the system message
- PII detection in user input — flag or redact before sending to external LLM providers

**Output guardrails** (before the response reaches the user):
- PII detection in responses — catch names, emails, IDs that shouldn't be returned
- Confidence / uncertainty signals — flag low-confidence answers for human review
- Policy compliance — domain-specific rules (e.g. "never give medical advice")

### Implementation approach

Guardrails are interceptors in the conduit chain or pre/post hooks in `chat_service.py`. Each guardrail is a function that takes input (or output) and returns either the same value (pass) or raises / modifies it (block/redact).

### Files involved

```
conduit/src/conduit/interceptors/         ← new guardrail interceptors
apex/src/apex/services/chat_service.py    ← wire guardrails into request path
apex/src/apex/core/config.py              ← guardrail config per agent
portal/src/app/(dashboard)/agents/       ← agent settings: enable/configure guardrails
```

### Why Apex owns this

Guardrails need domain context — what is this agent supposed to do, what org does it belong to, what policies apply. Apex has all of that. A generic external filter doesn't.

---

## 6. External Runtime & Agent Sessions

**Status:** Not built. See [Phase 1.5](phases/PHASE_1_5_RUNTIME_EXPOSURE.md).

Everything above assumes the agent is reached through the portal by a logged-in org
member. To put an agent in front of *real* users — customers on a website, people in
Slack, a partner's backend — the runtime needs a front door that isn't the control plane.

### What to add

- **Control-plane / runtime-plane split** — a public `/api/v1/public` surface separated
  from the member-authed control plane, so an operator can safely expose only the runtime.
- **Per-agent public tokens** — origin-bound, revocable credentials scoped to one agent.
  The agent (not the org) is the product boundary, so one org can run many agents in many
  products, fully isolated on cost, rate, analytics, and conversations.
- **Agent-session identity** — a non-member principal that namespaces a conversation
  without minting an Apex account per external user.
- **Per-agent perimeter** — rate limit (community) + cost cap / quota (enterprise) for
  untrusted external traffic.
- **Deployment division of responsibility** — operator owns TLS/proxy/scaling; Apex ships
  a safe-to-expose surface plus a reference proxy config.

### Why Apex owns this

It already sits in the request path with the agent's config, org, guardrails, and
monitoring. The runtime front door is core platform — and it's the same code the Cloud
SaaS tier needs, so it serves both deployment models. It's also the prerequisite under
every external integration (widget, channels, external API) in Phase 2.

---

## What We're Not Prioritizing

- **Fine-tuning module** — Apex can contribute at the data collection end (export labeled conversations) and evaluation end (score the trained model). The training itself always happens outside. Build the module only once you're running that loop regularly and need lineage tracking.
- **Channel integrations** (Slack, email, SMS) — valuable but dependent on having a stable core product first.
- **SDK / programmatic API** — for embedding Apex into other systems. Post-MVP.
- **Production hardening** — rate limiting, audit logs, advanced RBAC. When onboarding real orgs.
