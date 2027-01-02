# Deployment Guide

## Prerequisites

- Docker + Docker Compose v2
- A PostgreSQL instance with the `vector` extension enabled
- A Redis instance
- API keys for at least one LLM provider (OpenAI, Anthropic, Groq, or OpenRouter)

---

## One-command install (release images)

```bash
./scripts/install.sh            # or: curl -fsSL https://raw.githubusercontent.com/anqahq/apex-platform/main/scripts/install.sh | sh
```

Uses `docker-compose.release.yml`: published images `ghcr.io/anqahq/apex-api` and `apex-portal` (tag `APEX_VERSION`, default `latest`), no source mounts, and one published port (the portal, `APEX_PORT`, default 3000, bound to `127.0.0.1` unless `APEX_BIND=0.0.0.0`: the first registrant becomes owner and gets the bootstrapped key, so only expose it deliberately; the API, worker, Postgres, Redis and embeddings stay internal). The installer writes `.env` (mode 600, never overwritten) with generated `SECRET_KEY`, `POSTGRES_PASSWORD` and `APEX_ENCRYPTION_KEY`, and the `APEX_BOOTSTRAP_*` model variables. Choosing the local model also sets `APEX_ALLOW_PRIVATE_MODEL_URLS=true` and `COMPOSE_PROFILES=local`, which starts `ollama` and a one-shot `ollama-pull` for `APEX_LOCAL_MODEL` (default `qwen2.5:3b`). A 3B model on CPU is slow and a weak judge; use a cloud key for real evaluation.

Flags: `--non-interactive` (variables `APEX_INSTALL_MODE=local|cloud`, `APEX_BOOTSTRAP_PROVIDER`, `APEX_BOOTSTRAP_MODEL`, `APEX_BOOTSTRAP_API_KEY`, `APEX_LOCAL_MODEL`, `APEX_INSTALL_DIR`, `APEX_PROJECT` for the compose project name, default `apex-release`), `--no-start` (write `.env` only), `--no-key` (cloud without a key: the setup wizard asks for it). `APEX_SKIP_PULL=1` skips `compose pull` for locally built images; a missing image stops the installer with its name. On arm64 hosts the embeddings image uses TEI's `cpu-arm64-1.10` tag (`APEX_EMBEDDINGS_TAG`). Readiness through the published port: `GET /api/health` and `/api/health/ready` (200 or 503, status only).

---

## Manual install from source

### Quick start (bundled stack)

Runs Postgres, Redis, the embedding service (`embeddings`), the API, the job worker (`apex-worker`), and the portal in a single compose file. The optional `reranker` service is not started (it needs `--profile reranker`; see Embedding service).

```bash
git clone https://github.com/anqahq/apex-platform.git
cd apex-platform
cp .env.example .env
# Edit .env: set SECRET_KEY, POSTGRES_PASSWORD and APEX_ENCRYPTION_KEY
# (a Fernet key: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
docker compose up -d
```

Portal: http://localhost:3000  
API docs: http://localhost:8000/docs

Open the portal, register (the first account becomes the owner), then create a connection (provider keys pasted in the portal are stored encrypted), a model ref and an agent, and chat. A server env key such as `OPENAI_API_KEY` is only used if named in `APEX_SHARED_KEY_ENV_VARS`.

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

The optional cross-encoder `reranker` service (`BAAI/bge-reranker-base`) is off by default: start it with `docker compose --profile reranker up -d` and set `RERANKER_ENABLED=true`.

---

## Required environment variables

| Variable | Required | Description |
|----------|----------|-------------|
| `DATABASE_URL` | Yes | asyncpg connection string |
| `SECRET_KEY` | Yes | JWT signing secret — generate with `openssl rand -hex 32` |
| `REDIS_URL` | Yes | Redis connection string |
| `APEX_ENCRYPTION_KEY` | To store provider keys in the portal | Fernet key encrypting stored API keys — generate with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Comma-separated list rotates keys (first encrypts, all decrypt). Back it up: without it stored keys cannot be read |
| `APEX_SHARED_KEY_ENV_VARS` | No (empty by default) | Comma-separated names of server env vars that connections may read as provider key, e.g. `OPENAI_API_KEY,ANTHROPIC_API_KEY`. Opt in only on a single-tenant server or with self-registration off: every registrant is admin of their own org and could otherwise spend your provider credit. Such keys are only sent to the provider's default URL (Azure: the endpoint in `AZURE_OPENAI_ENDPOINT`); a custom base URL needs a pasted key. `SECRET_KEY`, `APEX_ENCRYPTION_KEY`, `DATABASE_URL`, `REDIS_URL`, `POSTGRES_*`, `LANGFUSE_*` and names containing `PASSWORD`/`SECRET` are never usable |
| `APEX_ALLOW_PRIVATE_MODEL_URLS` | No (`false`) | Set `true` to let `ollama` / `openai_compatible` connections use localhost, private-range or compose-service URLs (local Ollama, vLLM). Link-local and cloud-metadata addresses are always blocked; other providers never get private URLs |
| `APEX_TRUSTED_PROXIES` | No (empty) | Set this only when a reverse proxy you control in front of Apex overwrites `X-Forwarded-For` with the real client IP, and trust that proxy's exact address (`/32`), not a subnet. Used for rate limits and the audit log; a bad entry stops the API at startup |
| A provider key | Yes | Either paste it in the portal (needs `APEX_ENCRYPTION_KEY`), or set e.g. `OPENAI_API_KEY` and list it in `APEX_SHARED_KEY_ENV_VARS` |
| `POSTGRES_PASSWORD` | Yes (bundled stack) | Password of the bundled Postgres; the compose default is the placeholder `postgres` |

See `.env.example` for the full list with comments.

**Known limit:** behind the portal alone, all browsers share one rate-limit bucket (the API sees the portal as the client; the portal drops client-sent `X-Forwarded-For`, `Forwarded` and `X-Real-IP`). A reverse proxy in front of the portal does not change that, because the portal does not pass the client address on. For per-client limits the proxy must reach the API directly (route `/api/` to the API, as in the nginx example below), overwrite `X-Forwarded-For` with the real client IP, and be listed in `APEX_TRUSTED_PROXIES`.

**SAML SSO URLs:** the SP entity id, ACS URL and the Destination check are built from `PUBLIC_BASE_URL`, not from the request's Host, so they hold behind the portal proxy. Set `PUBLIC_BASE_URL` to the origin the browser and the IdP use (the portal origin when the browser only talks to the portal, e.g. `https://apex.example.com`) and `PORTAL_URL` to the portal origin; register `<PUBLIC_BASE_URL>/api/v1/auth/saml/<org-slug>/acs` at the IdP. `PUBLIC_BASE_URL` must be an absolute `http(s)` URL with a host; the API refuses to start otherwise, and an explicit default port (`:443`/`:80`) is treated as absent. After changing `PUBLIC_BASE_URL`, save the SSO config again so the stored entity id and ACS URL follow.

**SSO account linking:** an assertion never attaches an existing account to an org it is not already a member of (or holds a link invitation to): such a sign-in is refused (403); an unknown email gets a new SSO-only account. An SSO account has exactly one org: SSO also refuses super admins, accounts with a membership in another org (an invitation the user has not accepted is not a membership), and case-variant twins (`lower(email)` shared by two users). An SSO session can only act in the SSO org (no org switching), and a repeated assertion id is refused (401).

**Invitations:** inviting an existing account creates a *pending* invitation; the user sees it after signing in (`GET /auth/invitations`) and only their acceptance makes it a membership (`POST /auth/invitations/{org_id}/accept|decline`). Inviting a new address creates an inactive account and a one-time link (`/accept-invite?token=...`) shown to the inviting admin to hand over (the app sends no mail); the link activates only that invitation, never sets the password of an active account, and invitations from other orgs to the same address stay pending. SSO accounts keep exactly one org, so accepting a second org is refused for an account whose only org has an SSO config. Orgs with *Force SSO* are never reachable by password sessions: password login picks another org or is refused, and org switching and refresh refuse them. Inviting an account that already has an active membership into a Force SSO org is refused (it could only enter by SSO, and SSO accounts have exactly one org), as is accepting such an invitation.

**Link ownership (no email verification yet):** whoever holds the link for a new address controls that account, including every later invitation sent to it, until email verification exists. The inviting admin can use the link themselves. A never-activated account (created by an invitation, nobody signed in) is claimed by whoever proves the address first: registering that email, or an SSO sign-in at an org whose IdP asserts it, takes the account over with the claimer's credentials. A claim deletes every pending invitation on the account (and any role assignment for it) and voids all link tokens, so the claimer gets no access to the inviting orgs: **if an invite link you sent stops working, the address has been claimed.** Confirm with the person by another channel that they registered it themselves before inviting again; if they did not, do not invite that address again (the new invitation would go to whoever claimed it). Any new invitation waits for the account owner's acceptance. Once an account is active, invitations always wait for its owner's acceptance. Enabling Force SSO is refused for an admin who belongs to another org (SSO accounts have exactly one org, so they would lock themselves out).

**Known limit (SSO) and recommendation:** without email verification, whoever proves control of an address first (registering it, an SSO assertion, or the invite link) owns the account, and an unrelated org's IdP can assert any address; an org with its own IdP can therefore claim a never-activated address that another org invited and make it SSO-only. **Enterprise SSO deployments should wait for verified email domains per SSO config plus email verification at registration** (the planned next security item); until then this limit applies.

**Upgrade note (Force SSO):** accounts that are members of a Force SSO org and of another org, and org admins who kept a password login there, can no longer sign in to the forced org by password (login picks their other org or is refused). Existing API keys and access tokens of a newly forced org keep working until revoked or expired; refresh tokens stop working at the next refresh. Move such accounts to SSO with the membership fix below.

**Upgrade note (users in more than one org):** after this release, an existing account with a membership in more than one org, including accounts earlier versions auto-linked, gets 403 at SSO. Fix it by deleting the extra membership rows; deactivating them is not enough, because SSO counts inactive rows too. Back up first: the user loses access to those orgs, and the role assignments go too, so old roles do not come back on a re-invite. Inspect first with `SELECT organization_id, is_active FROM organization_members WHERE user_id = '<user_id>';`, then run, with `<user_id>` and `<sso_org_id>` filled in (the `EXISTS` guard makes a wrong id delete nothing):

```sql
BEGIN;

DELETE FROM role_assignments
WHERE user_id = '<user_id>'
  AND organization_id <> '<sso_org_id>'
  AND EXISTS (
    SELECT 1 FROM organization_members
    WHERE user_id = '<user_id>' AND organization_id = '<sso_org_id>'
  );

DELETE FROM organization_members
WHERE user_id = '<user_id>'
  AND organization_id <> '<sso_org_id>'
  AND EXISTS (
    SELECT 1 FROM organization_members
    WHERE user_id = '<user_id>' AND organization_id = '<sso_org_id>'
  );

COMMIT;
```

For a case twin, list both rows with `SELECT id, email FROM users WHERE lower(email) = lower('<email>');`, keep the user row that holds the SSO org membership and delete the other; deleting a user removes that user's memberships.

### Using OpenRouter

Paste the key in the portal, or set `OPENROUTER_API_KEY` in `.env` (forwarded to `apex` and `apex-worker`) and add it to `APEX_SHARED_KEY_ENV_VARS`. In the portal create a connection with provider **OpenRouter** (key env var `OPENROUTER_API_KEY`; base URL `https://openrouter.ai/api/v1` is prefilled), then a model ref whose model id is an OpenRouter id, e.g. `anthropic/claude-sonnet-4.5`.

## Tracing (OpenTelemetry, optional)

Tracing is **off by default**: with no endpoint set nothing is installed and nothing is exported. Traces are sent only to the OTLP/HTTP endpoint you set.

| Variable | Default | Description |
|----------|---------|-------------|
| `OTEL_EXPORTER_OTLP_ENDPOINT` | unset (off) | OTLP/HTTP collector base URL, e.g. `http://otel-collector:4318` (`/v1/traces` is appended) |
| `OTEL_SERVICE_NAME` | `apex-api` (compose sets `apex-worker` for the worker) | `service.name` resource attribute |
| `OTEL_SAMPLE_RATIO` | `1.0` | Fraction of new traces sampled (0.0–1.0); an incoming `traceparent` sampling flag is ignored, so callers cannot force tracing |

Spans cover incoming requests, database queries and outgoing httpx calls; the worker traces its jobs (runtime spans, outgoing httpx calls) but not its database polling. The generic OTLP export is scrubbed before it leaves the process: SQL is reduced to the operation and first table (`SELECT users`, no literals or parameters), exception events keep only `exception.type` (no message, no stack trace, no span status text), and URL attributes lose userinfo, query string and fragment. Request/response bodies and headers are not recorded; `/health*` and `/ready` are not traced. Both compose files pass the `OTEL_*` and `LANGFUSE_*` variables from `.env` to `apex` and `apex-worker`. Exporters time out after 10 s and shutdown waits at most 5 s. If tracing setup fails (for example a malformed endpoint) Apex logs the error type and runs untraced.

---

## Observability (optional)

Apex sends **nothing** to Langfuse (or anywhere else) unless `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` are all set. Only the LLM spans (`apex.chat`, `apex.run`, `gen_ai.chat`, `apex.tool`) are exported there, never DB/HTTP spans, prompts or completions. Basic auth over plain `http://` is refused unless the host is `localhost`/`127.0.0.1`/`::1` or `host.docker.internal` (an ERROR is logged and the Langfuse export stays disabled); use `https://`. If the host is not local (`localhost`/`127.0.0.1`), Apex logs one WARNING at startup that traces leave the host. It works independently of `OTEL_EXPORTER_OTLP_ENDPOINT`.

`docker-compose.observability.yml` is an extra file, never part of the default stack. It runs Langfuse v3 (web, worker) with its own Postgres, ClickHouse, Redis and MinIO (images pinned; it does not touch Apex's Postgres/Redis). Ports bind to `127.0.0.1` only; web UI on `http://localhost:3100`. It refuses to start unless every secret is set.

1. Generate the secrets (put them in `.env` next to `docker-compose.yml`; see `.env.example`):

   ```bash
   for v in POSTGRES_PASSWORD CLICKHOUSE_PASSWORD REDIS_PASSWORD MINIO_PASSWORD SALT; do echo "LANGFUSE_$v=$(openssl rand -hex 16)"; done >> .env
   echo "LANGFUSE_ENCRYPTION_KEY=$(openssl rand -hex 32)" >> .env
   echo "LANGFUSE_NEXTAUTH_SECRET=$(openssl rand -base64 32)" >> .env
   ```

2. Start Langfuse only (add `-f` files to your usual command; this does not restart Apex):

   ```bash
   docker compose -f docker-compose.yml -f docker-compose.observability.yml up -d \
     langfuse-web langfuse-worker
   ```

3. Open `http://localhost:3100`, sign up, create an organization and a project, then *Settings → API Keys → Create new API key*. Afterwards close sign-up: `echo "LANGFUSE_AUTH_DISABLE_SIGNUP=true" >> .env` and re-run the `up -d langfuse-web langfuse-worker` command (Langfuse `AUTH_DISABLE_SIGNUP`).
4. Set the keys in `.env` and recreate Apex:

   ```bash
   echo "LANGFUSE_HOST=http://host.docker.internal:3100" >> .env   # or the URL Apex can reach
   echo "LANGFUSE_PUBLIC_KEY=pk-lf-..." >> .env
   echo "LANGFUSE_SECRET_KEY=sk-lf-..." >> .env
   docker compose up -d apex
   ```

   Apex runs in the default compose network, so `localhost` inside its container is not Langfuse; use a host address it can reach (on Linux add `extra_hosts: host.docker.internal:host-gateway` or use the host IP). `host.docker.internal` counts as a non-local host for the startup warning.

Langfuse's own product telemetry is disabled in the compose file (`TELEMETRY_ENABLED=false`). To expose the UI beyond localhost, put it behind your reverse proxy with TLS.

---

## Health checks

`/health/live` answers 200 as long as the process runs (use it to decide a restart); `/health/ready` also checks the dependencies and answers 503 while one is not usable: `db`, `migrations` (database revision equals the migration heads; both use one connection, cached for 2 s), `redis` (`n/a` when no client is configured) and `startup`. `embedding` is reported in the body but never fails readiness (`n/a` while the model has not loaded; it is retried lazily), so the worker, which waits for a healthy API, can start (use it to decide whether to send traffic). Docker uses `/health/ready` for the API: the `HEALTHCHECK` in `apex/Dockerfile` and the `apex` service in both compose files. The `apex-worker` service has no HTTP port; its compose healthcheck checks the worker heartbeat (`apex.jobs.worker.heartbeat_age`), which overrides the image-level API probe. The older `/health` endpoint still works (the CI docker workflow uses it).

## Production checklist

- [ ] `SECRET_KEY` is a randomly generated value (not the placeholder)
- [ ] `POSTGRES_PASSWORD` is not the default `postgres`
- [ ] `APEX_ENCRYPTION_KEY` is set (generated Fernet key, backed up) if users store provider keys in the portal
- [ ] TLS termination is handled by a reverse proxy (nginx, Caddy, Traefik) in front of ports 8000 and 3000
- [ ] Sign-up stays closed (`APEX_ALLOW_SIGNUP=false`, the compose default) unless you run a public multi-tenant service; the first account on an empty install can still register, then invite others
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

    # Match or exceed MAX_UPLOAD_SIZE_MB (default 50) plus multipart overhead; the API itself
    # caps every other route at MAX_REQUEST_BODY_MB (default 2) and answers 413.
    client_max_body_size 51m;

    location /api/ {
        proxy_pass http://localhost:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
    }

    location / {
        proxy_pass http://localhost:3000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
}
```

> **The `/api/` block reaches the API directly**, so the API port (8000) must be reachable
> from the proxy. `docker-compose.release.yml` does not publish it (the portal proxies
> `/api` internally); publish it on the proxy host only (e.g. `127.0.0.1:8000:8000`) or
> run the proxy on the compose network. Set `APEX_TRUSTED_PROXIES` to the proxy address so
> `X-Forwarded-For` is believed for per-client rate limits.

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

## Backup and restore

`scripts/backup.sh` writes `backups/apex-<UTC timestamp>.dump` (`pg_dump --format=custom`;
a directory the script creates gets mode 700, files mode 600; `backups/` is git-ignored) and keeps the newest
`BACKUP_KEEP` files (default 7). `scripts/restore.sh --yes <file>` verifies the dump with
`pg_restore --list`, creates the `vector` extension if missing and restores with
`pg_restore --clean --if-exists --no-owner --single-transaction --exit-on-error` (all or nothing; stop the API and worker first). Nothing is uploaded off-host.

Both scripts use the bundled stack (`docker compose exec -T postgres ...`, user
`${POSTGRES_USER:-postgres}`, db `${POSTGRES_DB:-apex_db}`) unless `BACKUP_DATABASE_URL`
is set (libpq URL such as `postgresql://user@host:5432/apex_db`, no `+asyncpg`). Then local
`pg_dump`/`pg_restore`/`psql` are used; give the password through `PGPASSWORD` or
`~/.pgpass` (the scripts reject URLs with a password so it never lands on a command line).

### Restore drill

```bash
scripts/backup.sh
docker compose stop apex apex-worker
docker compose exec -T postgres psql -U "${POSTGRES_USER:-postgres}" -d postgres \
  -c "DROP DATABASE ${POSTGRES_DB:-apex_db} WITH (FORCE)" \
  -c "CREATE DATABASE ${POSTGRES_DB:-apex_db}"
scripts/restore.sh --yes backups/apex-<timestamp>.dump
docker compose start apex apex-worker
curl -f http://localhost:8000/health/ready
# then log in through the portal / POST /api/v1/auth/login with an existing user
```

For an external database, drop/recreate the database with your own `psql` and run the same
two scripts with `BACKUP_DATABASE_URL` exported.

### What is (not) backed up

- Redis is not backed up. It holds only counters and short-lived tokens; losing it logs
  users out and resets rate limits.
- Uploaded files: uploads are validated and parsed to text in memory
  (`services/uploads.py`, `routes/knowledge.py`, limited by `settings.max_upload_size_mb`)
  and the extracted content is stored in Postgres; `storage/file_storage.py` is an
  empty stub. No uploaded files live outside the database, so the dump covers them. Re-check
  this if you add file storage.
- Dumps contain credentials and tokens stored in the database (connection API keys, user
  password hashes, tokens). Protect them (file permissions, disk access) and encrypt them
  before moving them anywhere; that is the operator's responsibility.

### Upgrade notes

**Provider keys from the environment are opt-in.** Connections with `auth_type=env` only work if their variable is listed in `APEX_SHARED_KEY_ENV_VARS` (empty by default) and the connection uses the provider's default URL. After upgrading, existing env-var connections fail ("This environment variable is not available for connections") until the operator sets e.g. `APEX_SHARED_KEY_ENV_VARS=OPENAI_API_KEY` or the connection is switched to a pasted key. Compose no longer loads `.env` wholesale (`env_file` removed): only variables listed under `environment` reach the containers. Custom `ollama`/`openai_compatible` URLs on localhost or private hosts need `APEX_ALLOW_PRIVATE_MODEL_URLS=true`. Migration `d6a3c9e4f218` adds `connections:view` to every role with an `agents:*` permission.

**Rotating `APEX_ENCRYPTION_KEY`.** Prepend the new key (`new,old`), restart, then run `python -m apex.cli.reencrypt_keys` to re-encrypt every stored key with the first key. Only then remove the old key: stored keys still encrypted with a retired key become unreadable.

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
