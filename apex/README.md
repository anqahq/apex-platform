# Apex — Backend

FastAPI backend for the Apex platform. Handles agent management, RAG, chat, evaluation, and the eval worker.

**Not production-ready.** Open source for learning and demonstration.

---

## Stack

- **Framework**: FastAPI + SQLAlchemy 2.0 async + asyncpg + Alembic
- **Database**: PostgreSQL + pgvector (384-dim, all-MiniLM-L6-v2 embeddings)
- **Cache / Queue**: Redis (rate limits, tokens, quota counters); conversation state and jobs in Postgres
- **Auth**: JWT (python-jose, passlib/bcrypt)
- **LLM**: `AgentRuntime` (LangGraph + langchain-core chat models: OpenAI, Anthropic, Groq, Azure OpenAI, OpenAI-compatible/Ollama)
- **Package manager**: Poetry

---

## Key directories

```
apex/src/apex/
  api/
    main.py               ← FastAPI app entry point
    v1/routes/            ← all route handlers
  services/               ← business logic
  repositories/           ← data access (SQL only here)
  models/                 ← SQLAlchemy ORM models
  core/                   ← DB session, config, JWT auth
  storage/                ← vector store (pgvector)
  ml/rag/                 ← retrieval pipeline
  worker.py               ← the single job worker (Postgres `jobs` table)
```

---

## Running locally

```bash
# From repo root — full stack (recommended)
docker compose up -d

# Backend only
cd apex
poetry install
poetry run uvicorn apex.api.main:app --reload --host 0.0.0.0 --port 8000

# Job worker only
cd apex
poetry run python -m apex.worker

# Migrations
poetry run alembic upgrade head
# New migration:
poetry run alembic revision --autogenerate -m "description"

# Tests
pytest tests/unit
pytest tests/integration
pytest tests/e2e
```

---

## API routes (all prefixed `/api/v1`)

```
/auth              register, login, token/refresh, invite, accept-invite
/agents            CRUD + /tools, /chat, /conversations, /set-default
/knowledge         CRUD + /documents (upload, list, delete) + /search
/tools             CRUD
/connections       CRUD
/model-refs        CRUD
/evaluation/judge-configs      CRUD
/evaluation/runs               CRUD + /runs/{id}/scores/{id}/review
/evaluation/trends             score trends over time
/evaluation/test-suites        CRUD + /{id}/run + /{id}/runs + /{id}/compare
```

---

## Architecture rules

1. **Async-first** — `async def` for all I/O (DB, Redis, HTTP, file I/O)
2. **No raw SQL outside repositories** — services call repositories, not SQLAlchemy directly
3. **Pydantic for all external input** — request bodies, LLM responses, tool schemas
4. **Type hints required** — mypy encouraged in apex
5. **LLM calls only in services** — via `apex.runtime`; never in routes or repositories

---

## Evaluation worker

The one job worker (`apex/worker.py`, jobs in `apex/jobs/`) claims jobs from the Postgres `jobs` table: LLM-judge scoring, webhook delivery, schedules and retention.

- **Concurrency**: `asyncio.gather` + semaphore (`_JUDGE_CONCURRENCY=10`) for parallel judge calls per run.
- **Judge model**: determined by the run's snapshotted judge config — no global defaults.
- **Scores**: persisted as `EvaluationScore` with per-dimension scores and raw judge output.

See `docs/evaluation/README.md` for judge config details.

---

## Docs

- `docs/evaluation/README.md` — evaluation module, judge config, worker details
- `docs/training/README.md` — fine-tuning scope and options (not yet built)
