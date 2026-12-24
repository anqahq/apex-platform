# Apex rebuild plan

Status: approved direction, not started. Written 2026-12-24.

Apex is being rebuilt **in place, step by step** into a production-grade, focused
product. No big-bang rewrite: every step ships on its own and keeps the system
working, guarded by contract tests.

## Principles

- **Modular, functional, declarative.** Thin routes that only validate and delegate.
  Pure functions for transformations (mapping, validation, chunking, scoring).
  FastAPI `Annotated[..., Depends(...)]` dependencies instead of copy-pasted
  lookups. Side effects (DB, network, LLM) at the edges, behind small interfaces.
- **Route → Service → Repository** stays. SQL only in repositories, LLM calls only
  behind the `AgentRuntime` interface.
- **Measure before deciding.** Retrieval and model changes are accepted on eval
  numbers (recall@k, answer accuracy), not taste.
- **Near-zero cost.** Self-hosted, free components wherever possible; paid APIs
  only as a configuration switch.
- **Behavior is fixed first.** Contract tests (E2) before the runtime swap (E3).

## Final decisions

| Area | Keep / replace | Decision |
|---|---|---|
| API stack | Keep | FastAPI, Pydantic, SQLAlchemy 2 async, Alembic |
| Database | Keep | PostgreSQL + pgvector for app data and vectors |
| Data model | Keep | Org → Agent → ModelRef → Connection, agent_tools |
| Multi-tenancy | Keep | Org isolation, with real integration tests |
| Evaluation loop | Keep | Main differentiator; add evidence-aware evaluation |
| Portal | Keep, trim | Next.js 14, TanStack Query, Zustand, shadcn |
| LLM layer | Replace | Conduit → **LangGraph + `langchain-core` model integrations** behind an Apex `AgentRuntime` interface. No legacy LangChain chains/agents |
| Job queues | Replace | Redis BLPOP lists + 4 worker scripts → **Postgres job table** (`FOR UPDATE SKIP LOCKED`) + **one worker** |
| Conversation state | Replace | Redis → Postgres |
| Redis | Keep, narrowed | Only counters and short-lived tokens: rate limits, login lockout, refresh tokens, quota counters |
| Embeddings | Replace | In-process `all-MiniLM-L6-v2` → **self-hosted embedding service** (HF TEI or Ollama container) behind an OpenAI-compatible `/v1/embeddings` client. Start with `bge-small-en-v1.5` (384 dims, no migration); choose the final model by recall@k |
| Search | Replace | Vector-only → **hybrid**: Postgres full-text + pgvector, reciprocal rank fusion, optional reranker |
| RAG tool | Replace (after eval) | Tool with its own LLM call → **retrieval-only tool** returning passages + sources |
| Auth libraries | Replace | python-jose + passlib → **PyJWT + pwdlib (argon2)**, rehash on login |
| DB drivers | Replace | psycopg2 + asyncpg → asyncpg only (psycopg 3 only if Alembic needs sync) |
| Observability | Replace | Homemade logging/monitoring → **OpenTelemetry + Langfuse (self-hosted)** |
| PII | Replace | Homemade detector → Presidio, or keep minimal |
| Scope | Cut / hide | Fine-tuning, experiments (merge into eval), playbooks, schedules, webhooks, SSO registry, extra roles, retention worker, agent versioning, placeholder files, and their portal pages |

Correction recorded 2026-12-24: an earlier draft said "remove Redis entirely". Redis
also backs rate limiting, login lockout, refresh tokens and quota counters, which is
what it is good at, so it stays for those.

## Workstreams and order

| # | Workstream (factory feature) | File | Run by | Depends on |
|---|---|---|---|---|
| E0 | Public repo + CI baseline | [E0_PUBLIC_AND_CI.md](E0_PUBLIC_AND_CI.md) | **Operator + local agent** (touches `.github/workflows/`, repo settings) | — |
| E0B | CI baseline green | [E0B_CI_BASELINE.md](E0B_CI_BASELINE.md) | Factory (workflow edits by operator) | E0-S3 |
| E1 | Knowledge routes + confirmed bugs | [E1_KNOWLEDGE_ROUTES.md](E1_KNOWLEDGE_ROUTES.md) | Factory | E0B |
| E2 | Contract tests | [E2_CONTRACT_TESTS.md](E2_CONTRACT_TESTS.md) | Factory | E1 |
| E3 | Agent runtime → LangGraph | [E3_AGENT_RUNTIME.md](E3_AGENT_RUNTIME.md) | Factory | E2 |
| E4 | Retrieval quality | [E4_RETRIEVAL.md](E4_RETRIEVAL.md) | Factory | E2 (E4-T6 also E3) |
| E5 | Postgres jobs, one worker | [E5_JOBS.md](E5_JOBS.md) | Factory | E2 |
| E6 | Platform hygiene | [E6_HYGIENE.md](E6_HYGIENE.md) | Factory | E2 |
| E7 | Scope cut | [E7_SCOPE_CUT.md](E7_SCOPE_CUT.md) | Factory | E3, E5 |
| E8 | Observability + ops | [E8_OBSERVABILITY.md](E8_OBSERVABILITY.md) | Factory | E3 |

E4, E5 and E6 can run in parallel after E2. Workflow-file changes listed inside
factory epics are marked **(operator)**: the factory cannot push `.github/workflows/`.

## Factory conventions

- **One factory epic, `apex-rebuild`,** holds the whole plan, so progress and cost
  are read in one place.
- **One factory feature per workstream file** (`e0b-ci-baseline`,
  `e1-knowledge-routes`, …), each with its branch `feature/<name>`. A workstream's
  tasks are related and usually depend on each other, so they land as one feature
  pull request into `main`, reviewed and merged by the operator.
- **Workstreams depend on each other through their tasks** (e.g. E3-T1 waits on E2's
  last task), and a feature is finished before the next one starts from `main`.
- **Task size: one pipeline step (~45 min).** If a task looks bigger, split it.
- **Every task body is self-contained.** Workers see only the repo and the task body,
  not this conversation or other tasks. Each task lists the files, facts and a
  `Done when` section.
- **Workers have no Postgres/Redis.** Tasks write unit tests with fakes where
  possible; integration tests run in CI on the PR. All twelve CI checks are required
  in the pipeline, so a task PR merges into its feature branch only when everything
  is green.
- **Each task adds a `docs/DECISIONS.md` entry** (the `commit-msg` hook requires it
  for changes under `apex/`, `portal/`, `conduit/`) below the `<!-- New entries go
  below this line -->` marker, never inside the template block, and updates
  `docs/PROJECT_STATE.md` when a feature ships.
- **Tasks in one feature that run at the same time** often conflict on the top of
  `DECISIONS.md` and can clash semantically (E0B: T2's test vs T4's signature fix).
  The factory reworks conflicts by itself; required checks catch the clashes.
- **Models** are chosen when filing, from the factory's `models` list.

## Task format

Each epic file uses the planner format so tasks can be filed one-to-one:

```
### T<n>: Title
Outcome: pull-request | report
Depends on: T<m>, … | none
Scope: …
Done when: …
```
