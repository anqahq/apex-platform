# Apex

**Build, evaluate, and improve AI chat agents — without leaving your infrastructure.**

Apex is an open-source platform for the full agent lifecycle: configure agents with your own knowledge base and tools, evaluate them automatically and with human review, track score trends, catch regressions, and monitor production usage. Multi-tenant. Self-hosted. AGPL-3.0.

---

## Why Apex

| Problem | Apex solution |
|---------|---------------|
| No visibility into why agents fail | Evaluation runs score every turn; weak-spot clustering groups failures by topic |
| Eval results don't connect to production | Monitoring captures token usage, latency, and tool calls per request; same data model as eval |
| Hard to compare agent versions | Regression testing: run a test suite on two agent versions and see per-conversation score deltas |
| Vendor lock-in | Bring your own LLM (OpenAI, Anthropic, Groq, OpenRouter); bring your own Postgres and Redis |

---

## Quick start

```bash
curl -fsSL https://raw.githubusercontent.com/anqahq/apex-platform/main/scripts/install.sh | sh
```

The installer generates the secrets (`.env`, mode 600), asks one question (local model via Ollama, ~2 GB, or a cloud key), pulls the release images, starts the stack and prints the URL (http://localhost:3000). Open it and register: the first account becomes the owner. Re-running it keeps an existing `.env`. Scripted installs: `scripts/install.sh --non-interactive` (see the header of the script for the variables).

The manual path (clone, hand-made `.env`, build from source) is in [docs/deployment.md](docs/deployment.md#manual-install-from-source).

Full deployment guide: [docs/deployment.md](docs/deployment.md)

---

## Features

### Core features (AGPL-3.0)

- **Agents** — CRUD; attach knowledge bases, tools, and a model
- **Knowledge & RAG** — Upload documents; pgvector embeddings; semantic search
- **Tools** — Function, API, and RAG tools; attach to agents
- **Chat** — REST API + portal UI; conversation state in Postgres
- **Consumer experience** — Invite end users; role-based redirect to `/chat`
- **Web chat widget** — Embeddable `<script>` tag that adds a chat bubble to any page; Shadow DOM isolated; per-agent origin-bound tokens; theme + position configurable
- **Evaluation** — LLM judge configs; single / batch / conversation runs; async job worker
- **Human review** — Override judge scores with human scores + comments
- **Score trends** — 7/30/90-day line charts per agent
- **Test suites & regression** — Save conversations as suites; compare score deltas across runs
- **Weak spot clustering** — Group low-scoring conversations by topic
- **Monitoring** — Token usage, latency, error rate, tool call counts per agent

### Optional features (`APEX_FEATURES`)

Switched by the comma-separated `APEX_FEATURES` variable (commented out in `.env.example`). Unset means the default, `retention`; setting the variable replaces the default, and an empty value turns every optional feature off. Disabled features answer 404.

- `schedules` — background agent triggers
- `webhooks` — outbound event webhooks
- `sso` — SAML login endpoints (`/api/v1/auth/saml/...`)
- `custom_roles` — custom roles API (`/api/v1/roles`)
- `agent_versioning` — version history and rollback
- `retention` — data retention policies (on by default)

All of these are free under AGPL-3.0 and controlled only by the `APEX_FEATURES` switches above; there is no licence key.

---

## Repo layout

```
apex/       FastAPI backend, services, repositories, ORM models, job worker (Postgres job table)
portal/     Next.js 14 frontend (TypeScript, TanStack Query, shadcn/ui)
docs/       Architecture, deployment, API docs, decision log, roadmap
```

---

## Docs

- [Architecture](docs/architecture.md)
- [Deployment guide](docs/deployment.md)
- [API reference](docs/api.md)
- [Contributing](CONTRIBUTING.md)
- [Security policy](SECURITY.md)

---

## Stack

- **Backend**: FastAPI + SQLAlchemy 2.0 async + asyncpg + Alembic + Poetry
- **Database**: PostgreSQL + pgvector (384-dim vectors); hybrid search = Postgres full-text + pgvector, merged with RRF
- **Embeddings**: self-hosted Hugging Face TEI `embeddings` service by default (`BAAI/bge-small-en-v1.5`, OpenAI-compatible `/v1/embeddings`); optional `reranker` service (cross-encoder, `--profile reranker`, off by default)
- **Agent runtime**: LangGraph + langchain-core behind `AgentRuntime` (OpenAI, Anthropic, Groq, Azure OpenAI, OpenAI-compatible, Ollama)
- **Cache / Queue**: Redis (rate limits, lockout, refresh tokens, quota counters); conversation state and the job queue in Postgres (conversation TTL 1d; job table claimed with `FOR UPDATE SKIP LOCKED`, run by the `apex-worker` service)
- **Auth**: JWT (PyJWT); passwords hashed with argon2 (pwdlib, bcrypt hashes still accepted); API keys and public tokens hashed with bcrypt
- **Observability**: OpenTelemetry (OTLP/HTTP, off unless `OTEL_EXPORTER_OTLP_ENDPOINT` is set); optional self-hosted Langfuse (off unless all `LANGFUSE_*` keys are set)
- **Frontend**: Next.js 14 App Router + TypeScript + TanStack Query + Zustand + shadcn/ui

---

## License

AGPL-3.0 — see [LICENSE](LICENSE). If you run a modified version as a network service, you must offer its users the corresponding source code.
