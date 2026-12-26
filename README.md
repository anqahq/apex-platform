# Apex

**Build, evaluate, and improve AI chat agents — without leaving your infrastructure.**

Apex is an open-source platform for the full agent lifecycle: configure agents with your own knowledge base and tools, evaluate them automatically and with human review, track score trends, catch regressions, and monitor production usage. Multi-tenant. Self-hosted. Apache 2.0.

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
git clone https://github.com/anqahq/apex-platform.git
cd apex-platform
cp .env.example .env
# Edit .env: set SECRET_KEY, POSTGRES_PASSWORD and APEX_ENCRYPTION_KEY
# (a Fernet key: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
docker compose up -d
```

Provider API keys (OpenAI, Anthropic, Groq, OpenRouter, Azure OpenAI) can be pasted in the portal under **Connections** (or in the setup wizard); they are stored encrypted and need `APEX_ENCRYPTION_KEY`. Server environment variables such as `OPENAI_API_KEY` are **not** used by connections unless you opt in: a single-user install should either paste the key in the portal or set `APEX_SHARED_KEY_ENV_VARS=OPENAI_API_KEY` in `.env` (then choose \"Read key from server environment variable\" under Advanced). Do not opt in on a server where others can register.

The `.env.example` values for `SECRET_KEY` and `POSTGRES_PASSWORD` are placeholders; change them before any real use. The first start downloads the embedding model (`BAAI/bge-small-en-v1.5`, up to ~2 min) into the `embeddings` service; uploads made before it is ready are embedded once it is up.

Open **http://localhost:3000** → register (the first account becomes the owner; sign-up is then closed by default in Docker, so invite others from the portal, or set `APEX_ALLOW_SIGNUP=true` for a public service) → create a connection and model ref → create an agent → chat.

Full deployment guide: [docs/deployment.md](docs/deployment.md)

---

## Features

### Community (Apache 2.0)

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

### Enterprise (license required)

Set `APEX_LICENSE_KEY` to a valid key. Without it, the routes below answer 403 (`require_enterprise`, `apex/src/apex/api/dependencies.py`), even when the feature switch is on:

- `/api/v1/audit-logs` — audit log viewer (org admins)
- `/api/v1/orgs/quota` and `/api/v1/orgs/{org_id}/quota` — org quota
- `/api/v1/orgs/retention` and `/api/v1/orgs/{org_id}/retention` — retention policy (also needs `retention`)
- `/api/v1/auth/sso` — SSO configuration (also needs `sso`; the SAML login/ACS/metadata endpoints need only the switch)
- `/api/v1/roles` — custom roles (also needs `custom_roles`)
- `/api/v1/agents/{id}/versions...` — agent version history and restore (also needs `agent_versioning`)

See [ENTERPRISE_LICENSE.md](ENTERPRISE_LICENSE.md) for details.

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

Apache 2.0 — see [LICENSE](LICENSE).  
Enterprise features require a license key — see [ENTERPRISE_LICENSE.md](ENTERPRISE_LICENSE.md).
