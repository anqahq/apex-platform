# Apex

**Self-hosted chat agents over your own documents, with a built-in quality loop. Every change is tested before it ships, and every weak spot becomes a suggested fix.**

Apex is for teams with private data (HR, IT help, support, clinics, law firms) who want to run an agent themselves and prove it answers well. You configure an agent with your own knowledge base, save test suites of real questions, and on every change Apex asks the agent again, judges the answers (LLM judge plus human review) and shows before and after. Multi-tenant. Self-hosted. AGPL-3.0-only, no paid tier, no licence key.

It is not a visual workflow builder, a plugin marketplace or a tracing tool.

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

The images are `ghcr.io/anqahq/apex-api` and `ghcr.io/anqahq/apex-portal`, published by the release workflow (`latest` follows the newest `v*` tag). Pulling them may need a `docker login ghcr.io` while the packages are private.

---

## The quality loop in 5 minutes

With the HR policy pack (a fictional company's policies, 15 test questions):

1. **Install**: run the installer above and register.
2. **Start from the pack**: in the portal open **Agents**, create a new agent, and under **Start from a pack** press **Install hr-policy-assistant**. The agent, its six documents and its test suite are created; wait for "Knowledge ready".
3. **Run its suite**: press **Run the test suite**. The run opens at `/evaluation/<run id>` and scores every answer with the pack's judge.
4. **Weak spots**: open **Evaluation**, tab **Weak Spots**, pick the agent. Low-scoring conversations are grouped by topic.
5. **Suggest a fix**: on a group press **Suggest a fix**. Apex shows a diagnosis and a changed instruction (edit it if you like, **Save as draft**), saves it as the agent's draft and checks the draft against that weak spot's conversations. The live agent is untouched.
6. **Check before and after**: press **Open the check**. It shows **Before** (live), **After** (draft) and **Change**, per question, and whether the thresholds passed.
7. **Ship**: press **Ship draft**, then **Ship**. Only a person ships; the previous config stays in the version history.

The same check runs from CI: [docs/ci.md](docs/ci.md). Keep the agent as files and add your own packs: [docs/packs.md](docs/packs.md).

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
- `retention` — data retention policies (on by default)

All of these are free under AGPL-3.0 and controlled only by the `APEX_FEATURES` switches above; there is no licence key.

---

## Repo layout

```
apex/       FastAPI backend, services, repositories, ORM models, job worker (Postgres job table)
portal/     Next.js 14 frontend (TypeScript, TanStack Query, shadcn/ui)
cli/        `apex` command line (push, test, ship, export, pack install)
actions/    GitHub Action `actions/check`
packs/      Ready-made agent packs (HR policy assistant, IT helpdesk)
docs/       Architecture, deployment, CI, packs, API docs, decision log, roadmap
```

---

## Docs

- [Architecture](docs/architecture.md)
- [Deployment guide](docs/deployment.md)
- [CI for agents: CLI and GitHub Action](docs/ci.md)
- [Packs: format and how to write your own](docs/packs.md)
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
