# Architecture

## Layer diagram

```
HTTP Request
    │
    ▼
Route (FastAPI)          apex/src/apex/api/v1/routes/
    │  validates input, extracts org_id from JWT, delegates
    ▼
Service                  apex/src/apex/services/
    │  business logic; calls repositories and the agent runtime
    ├──► Repository       apex/src/apex/repositories/
    │       SQL via SQLAlchemy 2.0 async; never raw SQL outside here
    │       → PostgreSQL (asyncpg driver)
    │       → pgvector (384-dim all-MiniLM-L6-v2 embeddings)
    │
    ├──► AgentRuntime     apex/src/apex/runtime/
    │       LangGraph + langchain-core chat models; OpenAI / Anthropic / Groq /
    │       Azure OpenAI / OpenAI-compatible / Ollama; retry, timeout, usage summing
    │
    └──► Redis            rate limits, login lockout, refresh tokens, quota counters
    (conversation state: Postgres `conversation_states`, TTL=1d via hourly cleanup job)
```

**Rules that must not be broken:**
- SQL only in repositories.
- LLM calls only in services (via `AgentRuntime`).
- Routes only validate input and delegate.

## Data model

```
Organization ──< OrganizationMember >── User
Organization ──< Agent
Agent ──< AgentTool >── Tool
Agent ──  ModelRef ── Connection (provider + encrypted key env var)
Agent ──  KnowledgeBase ──< Document ──< VectorEmbedding
Agent ──< SavedConversation
SavedConversation ──< EvaluationRun ──< EvaluationScore
EvaluationRun ── EvaluationJudgeConfig (snapshotted at run time)
```

All resource rows carry `organization_id`. Every fetch by ID must verify
`resource.organization_id == caller_org_id` — see [CONTRIBUTING.md](../CONTRIBUTING.md).

## Multi-tenancy

Org isolation is enforced at the route layer: every parameterized route reads
`org_id` from the JWT payload and filters the fetch by it. A bare `repo.get(id)`
call must always be followed by `if not obj or obj.organization_id != org_id: 404`.

## Key directories

| Path | Contents |
|------|----------|
| `apex/src/apex/api/v1/routes/` | All HTTP endpoints |
| `apex/src/apex/services/` | Business logic |
| `apex/src/apex/repositories/` | Data access (SQL) |
| `apex/src/apex/models/` | SQLAlchemy ORM models |
| `apex/src/apex/core/` | Config, DB session, JWT security |
| `apex/src/apex/storage/` | Vector store abstraction |
| `apex/src/apex/ml/` | RAG retriever, evaluation judge, tool registry, guardrails |
| `apex/src/apex/worker.py` | Entry point of the single job worker (`apex/jobs/`: eval always; webhook, schedule, retention periodic jobs follow `APEX_FEATURES`) |
| `portal/src/app/(dashboard)/` | Next.js pages |
| `portal/src/lib/api/` | Typed API client |
| `apex/src/apex/runtime/` | AgentRuntime (LangGraph) |

Optional features are switched by `APEX_FEATURES` (comma-separated): `schedules`, `webhooks`, `sso`, `custom_roles`, `agent_versioning` (off by default) and `retention` (on by default). A disabled feature's routes answer 404; `GET /api/v1/meta/features` lists the enabled set.
