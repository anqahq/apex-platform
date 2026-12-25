# CLAUDE.md — Apex Platform

## Quick Navigation
| Need | Go to |
|------|-------|
| Backend entry point | `apex/src/apex/api/main.py` |
| API routes | `apex/src/apex/api/v1/routes/` |
| Business logic | `apex/src/apex/services/` |
| Data access | `apex/src/apex/repositories/` |
| ORM models | `apex/src/apex/models/` |
| DB/auth config | `apex/src/apex/core/` |
| Vector store | `apex/src/apex/storage/` |
| Job worker (eval; webhook, schedule, retention per `APEX_FEATURES`) | `apex/src/apex/worker.py`, `apex/src/apex/jobs/` |
| Frontend pages | `portal/src/app/(dashboard)/` |
| API client (FE) | `portal/src/lib/api/` |
| Custom hooks | `portal/src/lib/hooks/` |
| Agent runtime (LLM) | `apex/src/apex/runtime/` |
| **Docs map (read first)** | `docs/README.md` |
| Current status / what's done | `docs/PROJECT_STATE.md` |
| Why a change was made | `docs/DECISIONS.md` |
| Roadmap & plan | `docs/planning/` |
| Dev notes/TODO (local, gitignored) | `dev/TODO.md` |

---

## Stack (one line each)
- **Backend**: FastAPI + SQLAlchemy 2.0 async + asyncpg + Alembic + Poetry
- **DB**: PostgreSQL + pgvector (384-dim, all-MiniLM-L6-v2 embeddings)
- **Cache/Queue**: Redis (rate limits, lockout, tokens, quota counters); conversation state and the job queue live in Postgres
- **Auth**: JWT (python-jose, passlib/bcrypt)
- **Frontend**: Next.js 14 App Router + TypeScript + TanStack Query + Zustand + shadcn/ui + Tailwind
- **LLM runtime**: `AgentRuntime` (`apex/src/apex/runtime/`) — LangGraph + langchain-core chat models; OpenAI, Anthropic, Groq, Azure OpenAI, OpenAI-compatible/Ollama

---

## Architecture: Backend Layers

```
Route (FastAPI) → Service → Repository → SQLAlchemy Model → PostgreSQL
                         ↘ AgentRuntime (LLM calls)
                         ↘ Redis (rate limits / tokens / quota) + Postgres job table
                         ↘ pgvector (embeddings)
```

**Rule**: SQL only in repositories. LLM calls only in services (via `AgentRuntime`). Routes only validate/delegate.

---

## Architecture: Frontend

```
Next.js App Router → TanStack Query (server state) → Axios → /api/v1
                   → Zustand (UI state: sidebar, modals, auth)
                   → shadcn/ui primitives → custom feature components
```

**Rule**: Server Components by default. Add `"use client"` only for interactivity or hooks.

---

## Optional features (`APEX_FEATURES`, comma-separated)

`schedules`, `webhooks`, `sso`, `custom_roles`, `agent_versioning` — off by default; `retention` — on by default. Disabled → routes 404, portal hides them.

---

## Key Data Model Summary

```
Organization ──< OrganizationMember >── User
Organization ──< Agent >── ModelRef ── Connection (provider+key)
Agent ──< AgentTool >── Tool
Agent ── KnowledgeBase ──< Document ──< VectorEmbedding (pgvector)
Agent ──< SavedConversation ──< EvaluationRun ──< EvaluationScore
EvaluationRun ── EvaluationJudgeConfig
```

---

## API Routes (all prefixed /api/v1)

```
/auth              register, login, token/refresh
/agents            CRUD + /agents/{id}/tools, /chat, /conversations
/knowledge         CRUD + /documents (upload, list, delete) + /search
/tools             CRUD
/connections       CRUD
/model-refs        CRUD
/evaluation/judge-configs   CRUD
/evaluation/runs            CRUD + /runs/{id}/scores/{id}/review
/meta/features             enabled APEX_FEATURES set
```

---

## Dev Commands

```bash
# Full stack
docker-compose up -d

# Backend only
cd apex && poetry install && poetry run uvicorn apex.api.main:app --reload

# Frontend only
cd portal && npm install && npm run dev

# Widget bundle (run once after checkout; output: portal/public/widget.js)
cd portal && npm run build:widget

# Job worker (one process runs every job type)
cd apex && poetry run python -m apex.worker

# DB migration
docker-compose exec apex alembic upgrade head
# New migration:
poetry run alembic revision --autogenerate -m "description"

# Tests
pytest tests/unit | tests/integration | tests/e2e

# Utilities
scripts/start_fresh.sh        # clean rebuild
scripts/check_ports.sh
scripts/test_db_connection.sh
```

---

## Coding Rules

1. **Async-first**: `async def` for all I/O (DB, Redis, HTTP, file I/O)
2. **No raw SQL outside repositories**
3. **Pydantic for all external input** (request bodies, LLM responses, tool schemas)
4. **Type hints required** — encouraged in apex
5. **No AI as git author** — human stays as commit author; messages may be AI-written
6. **Don't over-engineer** — no helpers for one-time ops, no hypothetical future requirements
7. **Don't add comments/docstrings** to code you didn't change

---

## Project Memory & Workflow

Durable knowledge lives in `docs/` so you don't have to re-read the codebase to
reason about state. **Read `docs/README.md` first** — it's the retrieval map.

- **Status / what's done** → `docs/PROJECT_STATE.md` (single source of truth; the
  old "What's Done vs TODO" list here was retired because it kept drifting).
- **Why a change was made** → `docs/DECISIONS.md` (append-only).
- **Roadmap & plan** → `docs/planning/`.

**When you change code, write knowledge back (required):**
1. Add a `docs/DECISIONS.md` entry — *what + why + alternative rejected* — in the
   **same commit**. The `commit-msg` hook blocks commits that touch
   `apex/`/`portal/` without it. Trivial change → `[skip-log]` in the
   message.
2. If a feature shipped or a durable fact surfaced, update `docs/PROJECT_STATE.md`.
3. New clone? Run `./scripts/setup-hooks.sh` once to install the hook.

---

## AgentRuntime Patterns

```python
runtime = build_runtime()                       # apex.runtime.factory (AGENT_RUNTIME=langgraph)
result = await runtime.run(RunRequest(model=spec, messages=msgs, tools=[tool_spec]))
async with runtime.client(spec) as client:      # single calls (judge, guardrails, RAG answer)
    out = await client.complete(msgs, temperature=0.0)
```

Retry, timeout and usage summing (all model calls of a request) live in the runtime.
