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
# Edit .env: set SECRET_KEY and at least one LLM API key
# (OpenAI, Anthropic, Groq or OpenRouter)
docker compose up -d
```

Open **http://localhost:3000** → register → create a connection and model ref → create an agent → chat.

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

Switched by the comma-separated `APEX_FEATURES` variable; `retention` is on by default, the rest are off. Setting the variable replaces the default.

- `schedules` — background agent triggers
- `webhooks` — outbound event webhooks
- `agent_versioning` — version history and rollback
- `retention` — data retention policies (on by default)

### Enterprise (license required)

- SSO (SAML / OIDC) — switch `sso`
- Advanced RBAC (custom roles) — switch `custom_roles`
- Audit log export (CSV / JSON / SIEM)
- API key management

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
- **Database**: PostgreSQL + pgvector (all-MiniLM-L6-v2, 384-dim)
- **Cache / Queue**: Redis (rate limits, lockout, refresh tokens, quota counters); conversation state in Postgres (TTL=1d)
- **Auth**: JWT (python-jose, passlib/bcrypt)
- **Frontend**: Next.js 14 App Router + TypeScript + TanStack Query + Zustand + shadcn/ui

---

## License

Apache 2.0 — see [LICENSE](LICENSE).  
Enterprise features require a license key — see [ENTERPRISE_LICENSE.md](ENTERPRISE_LICENSE.md).
