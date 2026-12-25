> Historical: Conduit was replaced by the Apex AgentRuntime (LangGraph) in E3, see docs/planning/rebuild/E3_AGENT_RUNTIME.md.

# MVP Design — Apex Knowledge Assistant

*Last updated: 2026-03-09*

---

## Problem Statement

Organizations of any size need a way to let employees search and navigate internal knowledge — policies, HR info, IT support, shipping rules, etc. — without digging through shared drives or bothering colleagues.

Apex solves this by letting admins upload documents and configure an AI assistant that employees can talk to naturally.

---

## Guiding Principles

1. **Privacy-first** — organizations own their data entirely; we own nothing
2. **Self-hostable** — runs on their infrastructure, their network, their rules
3. **Open source** — no vendor lock-in, auditable, community-driven
4. **Simple operations** — minimize moving parts; one database beats two
5. **OSS LLMs first** — third-party providers (OpenAI, Anthropic) are supported but not the pitch

---

## MVP Scope

### What ships in MVP

| Feature | Who uses it |
|---------|------------|
| Upload documents (PDF, DOCX, etc.) | Admin |
| Manage knowledge bases | Admin |
| Configure LLM connection (OSS or cloud) | Admin |
| Create and configure the assistant agent | Admin |
| Build RAG tools from internal API endpoints | Admin |
| Chat with the assistant | Admin + Consumer |
| Invite employees (consumer accounts) | Admin |

### What is hidden (code stays, UI hidden)

- Evaluation / LLM-as-judge
- Fine-tuning
- Experimentation / A/B testing
- Monitoring dashboard
- Playbooks
- Schema definition

These ship in future versions once the core is validated.

---

## User Roles

Two roles, one app, different views.

### Admin
- Full dashboard: Knowledge, Agent Setup, Connections, Tools, Chat preview
- Manages the organization's knowledge and assistant configuration
- Invites employees
- Maps to existing `org_admin` role in the DB

### Consumer (Employee)
- Lands directly on the Chat page — nothing else visible
- No nav, no setup, no configuration
- Just asks questions and gets answers
- Maps to existing `end_user` role in the DB

> Both roles log in to the same app. Role-based routing handles the split.

---

## Admin Onboarding Flow (Happy Path)

```
1. Register organization → creates admin account
2. Connect LLM  →  pick provider, enter URL or API key
3. Upload documents  →  create knowledge base, upload files
4. Create agent  →  attach knowledge base, pick model, write system prompt
5. Invite employees  →  they get consumer accounts, see only chat
```

Linear. Obvious. No dead ends.

---

## Database Design Decision

### Who owns the database

**The organization.** Apex connects to their database via a connection string. We store nothing.

```env
DATABASE_URL=postgresql+asyncpg://user:pass@their-host:5432/apex
```

On startup, Apex runs Alembic migrations against their database automatically. They control backups, encryption at rest, access, and retention.

### Relational vs Vector vs Mixed

**Decision: PostgreSQL + pgvector. One database.**

| Option | Verdict | Reason |
|--------|---------|--------|
| PostgreSQL + pgvector | ✓ Chosen | Single system, org brings it, pgvector handles millions of embeddings |
| Separate vector DB (Pinecone, Weaviate, Qdrant) | ✗ Rejected for MVP | Two systems to manage, hosted SaaS defeats privacy pitch |
| Pure relational (no vectors) | ✗ Not viable | RAG requires vector search |

pgvector is fast enough for every realistic org size in this use case. A pluggable vector store abstraction already exists in the codebase — Qdrant/Weaviate can be added later for power users without breaking anything.

**Supported Postgres hosting options (all support pgvector):**
- Self-hosted on org servers (full air-gap)
- AWS RDS / Aurora
- Azure Database for PostgreSQL
- Google Cloud SQL
- Neon, Supabase (managed, org still owns data)

---

## State Management Decision (Redis vs In-Memory)

### The problem

Conversation state (chat history per session) currently requires Redis. This is a second service orgs must run and configure, which adds operational overhead.

### Decision: configurable, Redis optional

Organizations choose via environment variable:

```env
# Option A — in-memory (default, zero setup)
CONVERSATION_STATE_BACKEND=memory

# Option B — Redis (for production / multi-instance)
CONVERSATION_STATE_BACKEND=redis
REDIS_URL=redis://their-redis:6379/0
```

| Backend | When to use |
|---------|------------|
| `memory` | Single-server deployments, small orgs, development, trying it out |
| `redis` | Multi-instance / load-balanced deployments, production at scale |

**Tradeoffs of in-memory:**
- Conversation history lost on process restart
- Does not work across multiple API server instances
- Fine for most small/medium orgs starting out

**Redis remains supported** — orgs that need it configure it. The default removes the ops burden for everyone else.

This also applies to the evaluation job queue (currently Redis-backed). For MVP, evaluation is hidden, so this only affects conversation state.

---

## LLM Provider Strategy

### Priority order

1. **Self-hosted / OSS (tier 1)** — privacy-first, no data leaves the org
2. **Private cloud (tier 2)** — Azure OpenAI, data stays within org's cloud agreement
3. **Third-party SaaS (tier 3)** — OpenAI, Anthropic, Groq — supported but not the pitch

### Providers to support

| Provider | Type | Implementation |
|----------|------|---------------|
| Ollama | Self-hosted OSS | OpenAI-compatible API, add `base_url` param |
| Custom OpenAI-compatible endpoint | Self-hosted / any | Generic provider with configurable `base_url` — covers vLLM, LM Studio, LocalAI, HF TGI |
| Azure OpenAI | Private cloud | OpenAI SDK with Azure config |
| OpenAI | Third-party | Already in conduit |
| Anthropic | Third-party | Already in conduit |
| Groq | Third-party | Already in conduit |

The "custom OpenAI-compatible" provider is the key addition — it gives orgs full flexibility to run any model on their own hardware and plug it in.

---

## Security Posture

- LLM API keys stored as environment variables (never in the database)
- All data stays on org infrastructure (DB, Redis, files)
- Self-hosted LLM option means inference never leaves the org network
- JWT auth, RBAC by organization
- No telemetry or phone-home in the open source build
