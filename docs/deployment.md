# Deployment Guide

## Prerequisites

- Docker + Docker Compose v2
- A PostgreSQL instance with the `vector` extension enabled
- A Redis instance
- API keys for at least one LLM provider (OpenAI, Anthropic, or Groq)

---

## Quick start (bundled stack)

Runs Postgres, Redis, the API, the job worker (`apex-worker`), and the portal in a single compose file.

```bash
git clone https://github.com/your-org/apex.git
cd apex
cp .env.example .env
# Edit .env: set SECRET_KEY, LLM API keys, and POSTGRES_PASSWORD
docker compose up -d
```

Portal: http://localhost:3000  
API docs: http://localhost:8000/docs

---

## Bring your own database

Use `docker-compose.external-db.yml` if you have an existing Postgres + Redis:

```bash
cp .env.example .env
# Set DATABASE_URL and REDIS_URL to point at your instances
# Enable pgvector on your Postgres first:
psql -c "CREATE EXTENSION IF NOT EXISTS vector;"
docker compose -f docker-compose.external-db.yml up -d
```

---

## Embedding service

Documents and search queries are embedded by an OpenAI-compatible service. Both compose files
ship an `embeddings` service (Hugging Face TEI, CPU, `BAAI/bge-small-en-v1.5`, 384 dims) and pass
`EMBEDDING_PROVIDER`, `EMBEDDING_MODEL`, `EMBEDDING_BASE_URL`, `EMBEDDING_API_KEY` and
`EMBEDDING_QUERY_PREFIX` to the API and the worker. The first start downloads the model (up to
~2 min); the `embed_documents` job retries transient failures with backoff, so uploads made
meanwhile are embedded once the service is up. `EMBEDDING_PROVIDER` defaults to
`openai_compatible`. In-process embeddings (`EMBEDDING_PROVIDER=local`) need the
`local-embeddings` poetry extra (sentence-transformers + torch), which the Docker image does not
install; without it the provider fails with a message naming the extra.

---

## Required environment variables

| Variable | Required | Description |
|----------|----------|-------------|
| `DATABASE_URL` | Yes | asyncpg connection string |
| `SECRET_KEY` | Yes | JWT signing secret — generate with `openssl rand -hex 32` |
| `REDIS_URL` | Yes | Redis connection string |
| At least one of `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GROQ_API_KEY` | Yes | LLM provider key |
| `APEX_LICENSE_KEY` | No | Enterprise license key |

See `.env.example` for the full list with comments.

---

## Production checklist

- [ ] `SECRET_KEY` is a randomly generated value (not the placeholder)
- [ ] `POSTGRES_PASSWORD` is not the default `postgres`
- [ ] TLS termination is handled by a reverse proxy (nginx, Caddy, Traefik) in front of ports 8000 and 3000
- [ ] `DEBUG=false` (default)
- [ ] `RUN_MIGRATIONS_ON_STARTUP=false` — run `alembic upgrade head` in an init container or separately
- [ ] API keys are injected as secrets, not baked into images
- [ ] Redis is not exposed to the public internet
- [ ] Widget built before deployment: `cd portal && npm run build:widget` (produces `portal/public/widget.js`)

---

## Reverse proxy (nginx example)

```nginx
server {
    listen 443 ssl;
    server_name your-domain.com;

    location /api/ {
        proxy_pass http://localhost:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }

    location / {
        proxy_pass http://localhost:3000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
}
```

> **This config exposes the whole control plane** — appropriate when every route is
> behind org-member auth and only trusted/internal users reach it. To serve **external,
> non-employee users** (public website widget, channels, partner backends), expose only
> the runtime plane (`/api/v1/public`) and keep the control plane internal. See
> [External Runtime Deployment](deployment/EXTERNAL_RUNTIME.md) for the split config,
> per-agent token hygiene, and web widget embed instructions.

---

## Database migrations

```bash
# Apply all pending migrations
docker compose exec apex alembic upgrade head

# Create a new migration after model changes
cd apex && poetry run alembic revision --autogenerate -m "description"
```

---

### Upgrade notes

**Embedding model change (MiniLM -> bge-small).** The default model moved from
`all-MiniLM-L6-v2` to `BAAI/bge-small-en-v1.5`. Both are 384-dimensional, so nothing errors, but
vectors from different models live in different spaces and old vectors give meaningless search
results. Migration `b4e9a1c7d205` adds `embedding_meta`, which records the model of the stored
vectors (seeded with `all-MiniLM-L6-v2` when vectors already exist; correct the row if you ran a
different model). The API and the worker log a warning at startup when `EMBEDDING_MODEL` differs
from the recorded model. After upgrading, either keep `EMBEDDING_MODEL=all-MiniLM-L6-v2` (with
the `local` provider or a matching service) or re-embed:

```bash
python -m apex.cli.reembed --all     # records the new model when every chunk is ready
```

**Full-text migration (`a7c1e4f2b9d3`).** It adds a generated `tsvector` column to
`vector_embeddings`, which rewrites the whole table under an ACCESS EXCLUSIVE lock (search and
embedding block meanwhile) and then builds a GIN index. Plan downtime on large tables.

---

## Scaling

The API and worker are stateless (state is in Postgres; Redis holds rate limits, tokens and quota counters). Run multiple
replicas behind a load balancer. The `apex-worker` can scale horizontally — each
instance claims jobs from the Postgres `jobs` table (`FOR UPDATE SKIP LOCKED`), renews the lease of its running job every
`LEASE_SECONDS/3`, and the schedule tick and webhook retry sweep claim their rows before running them.
