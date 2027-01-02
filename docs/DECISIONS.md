# Decision Log

Append-only record of **why** we did things — the intent, the trade-off, the
alternative we rejected. Git tells you *what* changed; this tells you *why*.

**How to use**
- Newest entry on top.
- One entry per meaningful commit (reference its short SHA once known).
- Capture the reasoning that won't survive in a diff: the alternative considered
  and why it lost, the constraint that forced the choice.
- Enforced by `hooks/commit-msg`: any commit touching `apex/`, `portal/`, or
  `conduit/` must update this file, unless the message contains `[skip-log]`.

**Entry shape**
```
## YYYY-MM-DD · <short title>
**Commit:** <short-sha>
**What:** one line — the change.
**Why:** the reasoning / the problem it solves.
**Alternatives rejected:** what else we considered and why it lost. (omit if none)
```
<!-- New entries go below this line, newest first. Never inside the template block above. -->

## 2027-01-02 — Checks and run on change (B3)

**What:** `evaluation_checks` (target run, baseline run, thresholds, `passed`/`completed_at`), pure `evaluate_gate(rows, thresholds)`, `POST /evaluation/test-suites/{id}/check`, `GET /evaluation/checks/{id}`. The verdict is computed on read from the two runs; it is only stamped (`claim_completion`, an atomic UPDATE) when the evaluation job ends the second run, so `check.completed` fires once. Saving a draft queues a `suite_run` job (check) per `run_on_change` suite, a knowledge-base upload/delete queues one (plain `live` run) per such suite of the agents using the KB. The job is deduped per suite+target and delayed 5 minutes (`RUN_ON_CHANGE_DEBOUNCE`), so it is a trailing debounce: it tests the draft as it is then. `run_on_change` is now settable on suites (create/patch/response).

**Why:** a gate must compare before/after replayed now, not against a stale run; a stored verdict would go stale if thresholds or runs change and needs a second write path, while the stamp is only the once-only latch for the webhook. A job-queue dedupe key only collapses *active* jobs, so the delay is what makes "one per suite per window" true.

**Alternatives rejected:** a fixed 10-minute bucket in the dedupe key (the first save would test a draft that is already outdated, later saves would be ignored); storing the gate result (stale, duplicate truth); per-request judge for run-on-change (a change has no user to pick one, so the judge of the suite's latest run is reused and a never-run suite is skipped).

## 2027-01-02 — Replay worker registers the same guardrail providers as the API (B3)

**What:** `guardrails/bootstrap.build_guardrail_registry(env)` registers pattern, no-op and, by `LAKERA_ENABLED` / `PERSPECTIVE_ENABLED`, Lakera and Perspective. The API lifespan and the worker's replay guardrails both call it.

**Why:** a replay must behave like live chat, or a check compares two different guardrail behaviours.

**Alternatives rejected:** copying the env checks into the worker (drifts); a registry on worker start (the replay builds its service per job, the registry is cheap and stateless).

## 2026-12-26 — Request body size limit, poetry lock fix, Postgres conversation-state tests

**What:** (1) `apex/api/body_limit.py`: pure ASGI middleware, outermost, answering 413 `{detail, request_id}` when `Content-Length` exceeds the limit (app never called) or when streamed bytes (chunked / no Content-Length) pass it. Limit: `MAX_UPLOAD_SIZE_MB` + 64 KiB multipart overhead for `.../documents/upload-files`; `MAX_REQUEST_BODY_MB` (new, default 2) elsewhere. nginx example in docs/deployment.md gets `client_max_body_size`. (2) Dropped `source = "pypi"` from the darwin torch line (no such source declared; PyPI is the default), `poetry lock` changed only the content-hash. (3) Integration tests for `PostgresConversationStateStore` built explicitly (update/TTL reset, restart survival, principal/org isolation, cleanup job), independent of `CONVERSATION_STATE_BACKEND`.

**Why:** Starlette spools the whole multipart body before the per-file size check; `poetry check --lock` failed; CI runs the memory backend so the Postgres store was untested.

**Alternatives rejected:** checking only Content-Length (chunked bodies bypass it); a BaseHTTPMiddleware (buffers, runs after parsing starts); declaring a `pypi` source (changes resolution semantics).

## 2026-12-25 — Close open self-registration by default outside development (APEX_ALLOW_SIGNUP)

**What:** `Settings.allow_signup` (`APEX_ALLOW_SIGNUP`, tri-state). `core/signup.effective_allow_signup`: explicit value wins; unset means open for `development`/`test`, closed otherwise. When closed, `POST /auth/register` answers 403 "Sign-up is closed on this server. Ask an administrator for an invitation." except while no user exists (first-user bootstrap). The check takes a transaction-scoped Postgres advisory lock before counting users, so a concurrent second first-registration waits, then sees the first user and is refused. Invites, accept-invite, login, refresh and SAML provisioning are untouched. `GET /meta/features` gains `signup_open` (true when the policy is open or no user exists); the register page shows the closed message and a login link, the login page hides "Create account". Compose files default `APEX_ALLOW_SIGNUP` to `false` (they run as "development", so the environment default alone would not close them); `.env.example`, deployment checklist and README updated.

**Why:** register makes every registrant admin of a new org; on a self-hosted server that is an open door.

**Alternatives rejected:** keying only on `ENVIRONMENT` (compose runs as development); an env-only switch with no bootstrap (fresh installs could not create an owner); a unique-index or app-level flag for the first user (the advisory lock is simpler and needs no migration).

## 2026-12-25 — Provider-key review fixes: env-key policy, SSRF guard, delete, permissions (PK-T3)

**What:** (A) Server env vars are the operator's, tenants bring their own keys. `APEX_SHARED_KEY_ENV_VARS` (comma-separated, **empty by default**) is the only list of variables a connection may read; validated on create, update (when env-relevant fields change) and test (400), and enforced again in `resolve_api_key` so old rows fail closed at use time. Hard deny whatever the config: `SECRET_KEY`, `APEX_ENCRYPTION_KEY`, `DATABASE_URL`, `REDIS_URL`, `POSTGRES_*`, `LANGFUSE_*`, names with `PASSWORD`/`SECRET` (the latter two patterns yield to an allowlisted `*_API_KEY` name). An env key is only sent to the provider's default URL (Azure: the operator's `AZURE_OPENAI_ENDPOINT`); a custom base URL needs a pasted key; keyless (`none`) is unaffected. Unset, denied and non-allowlisted names give one message ("This environment variable is not available for connections"), so no existence oracle. Judge configs and the retrieval-eval CLI go through the same function. (B) `core/url_guard.check_url` (pure, resolver injected; all A/AAAA records) always blocks link-local, metadata names/IPs, unspecified, multicast/reserved; loopback, private ranges and single-label hosts only for `ollama`/`openai_compatible` with `APEX_ALLOW_PRIVATE_MODEL_URLS=true` (default false). Applied on save, test, model list, chat and the evaluation judge; probes use `follow_redirects=False`; the message is fixed ("blocked address"). DNS is resolved once at check time (a rebinding race between check and connect remains). Compose: `env_file` removed; `APEX_ENCRYPTION_KEY`, `APEX_SHARED_KEY_ENV_VARS`, `APEX_ALLOW_PRIVATE_MODEL_URLS` (and `APEX_LICENSE_KEY`, `PUBLIC_BASE_URL`, `PORTAL_URL` on `apex`) listed explicitly. Model-list cache key = (connection id, org, provider, base_url, auth_type, env var, api_version, key_updated_at), per process, 10 min TTL; no manual invalidation needed. Updating a stored-key connection's `base_url` or `provider` requires a new `api_key` in the same request. Probe returns a `ProbeStatus` (ok / key_rejected / error) instead of substring matching. `ConnectionKeyHealth._update` still swallows but logs at ERROR with the exception type only. (C) `DELETE /connections/{id}` no longer has `?force`: the agents FK is RESTRICT, so force could never work; the 409 lists the agents and says to reassign first; the portal's "Delete anyway" is gone. (D) `connections:view`/`manage` added to the portal's `ALL_PERMISSIONS`; migration `d6a3c9e4f218` adds `connections:view` to every role (system or custom) holding an `agents:*` permission (`roles.permissions` is JSONB, so the jsonb operators in c5f2b8d3e107 are correct). API keys: `/connections` previously needed only a login, so scoped keys had access; `agents:read`/`agents:write` scopes now map to `connections:view` too. `python -m apex.cli.reencrypt_keys` re-encrypts stored keys with the first `APEX_ENCRYPTION_KEY` for rotation.

**Why:** `/auth/register` makes every registrant admin of a new org, so `connections:manage` stopped no one from pointing a server env key (or `SECRET_KEY`) at an attacker URL, or from using the server for SSRF.

**Alternatives rejected:** allowlist default of the standard provider variables (any registrant could spend the owner's credit); blocking only by hostname (DNS and IPv6 bypass); following redirects with a re-check (not needed for model lists); keeping `?force` (cannot succeed); cascading deletes of agents.

**Upgrade:** existing env-var connections stop working until the operator sets `APEX_SHARED_KEY_ENV_VARS` (see docs/deployment.md upgrade notes). Downgrade of the migration removes `connections:view` from custom agent roles only.

## 2026-12-25 — Portal: pasted provider keys, test button, live model picker, wizard step (PK-T2)

**What:** One `ConnectionForm` (`components/connections/`) serves the connections page (create, edit, replace key) and the onboarding wizard's first step ("Connect a model provider"). Provider cards carry preset base URLs (editable only for Azure, Ollama, Other). The key is a password field with show/hide, kept in component state only and cleared after a successful save; keys are sent with direct API calls, not `useMutation`, so they never enter React Query's mutation cache (no storage use either). "Test connection" calls `POST /connections/test` (or `/connections/{id}/test` when editing) and shows "Connected — N models available" or the API's plain error; saving without a passing test is allowed with a warning. Advanced (collapsed) holds the env-var option and Azure API version; a 400 about `APEX_ENCRYPTION_KEY` opens it. The list never shows keys: `…last4`, updated/added times, last used, red "Key rejected" badge with Replace key. Delete 409 shows the agents message and a confirm that resends with `force=true`. Without `connections:manage` the list is read-only. `ModelPicker` (models page) is a searchable combobox over `GET /connections/{id}/models` (React Query, 5 min) with "use custom id" and free-text fallback on error/empty. Test-agent page links a "was rejected by the provider" error to `/connections?replace=<id>`.

**Why:** Operators paste keys in the portal instead of editing server env.

**Alternatives rejected:** duplicating the form in the wizard; `useMutation` for key-bearing calls (variables stay in the mutation cache); resolving "updated by" to a name (API returns only the user id; the UI says "you" or "a teammate"). Portal has no component test setup (only Playwright for the widget), so no component tests were added.

## 2026-12-25 — Encrypted provider keys on connections (PK-T1)

**What:** Connections can store a provider API key (`auth_type="stored"`, write-only `api_key`). The key is Fernet-encrypted with `APEX_ENCRYPTION_KEY` (comma-separated list = rotation: first encrypts, all decrypt; `core/secret_box.py`). Without that setting, saving a key is refused with 400 ("Set APEX_ENCRYPTION_KEY on the server to store API keys"); env-var connections keep working. New columns `api_key_encrypted`, `api_key_last4`, `key_updated_at`, `key_updated_by`, `last_used_at`, `key_status` (ok|rejected|unknown); responses carry everything except the key and ciphertext. New endpoints `POST /connections/test`, `POST /connections/{id}/test`, `GET /connections/{id}/models` (10 s timeout, in-memory 10 min cache per connection, 502 on failure); model ids stay free text. New permissions `connections:manage` (org_admin; super_admin via `*`) and `connections:view` (agent_builder, content_manager, analyst); a data migration adds `connections:view` to the stored built-in roles. One resolver (`services/connection_keys.resolve_connection_key`) serves chat and the evaluation judge (snapshots now carry `connection_id`, never the key). A 401/403 from the provider sets `key_status=rejected` (own transaction) and raises `ProviderAuthError` (502, "The API key for connection X was rejected by the provider"); `last_used_at` is written at most once a minute. Audit: create/update/delete, `connection.key_replaced`, `connection.test_failed` (actor + last4 only); `api_key` is redacted in `redact_secrets` and dropped from OTel attributes. `DELETE` of a connection used by agents returns 409 listing agent names unless `?force=true` (agents' `model_ref` FK is RESTRICT, so force still fails with 409 while agents reference its model refs). Compose: `env_file: .env` (`required: false`) on `apex` and `apex-worker`.

**Why:** Operators paste keys in the portal instead of editing server env; only admins may manage them.

**Alternatives rejected:** reusing `SECRET_KEY` for the Fernet key (rotating the JWT secret would orphan all stored keys); a Redis model-list cache (in-process is enough, 10 min TTL); per-call `last_used_at` writes.

**Follow-up:** webhook secrets still use the `SECRET_KEY`-derived Fernet (`core/security.encrypt_secret`); moving them to `APEX_ENCRYPTION_KEY` is out of scope here. Azure model listing returns base models (`/openai/models`), not deployment names.

## 2026-12-25 — OpenRouter as an LLM provider

**What:** Provider `openrouter` is served by the existing OpenAI-compatible path (`ChatOpenAI`) with default base URL `https://openrouter.ai/api/v1` and a required key (`DEFAULT_KEY_ENV_VARS["openrouter"] = OPENROUTER_API_KEY`). `OPENROUTER_API_KEY` is forwarded to `apex` and `apex-worker` in both compose files. The judge works through the same `ModelSpec`. Portal connection form gets an "OpenRouter" kind (stored as `vendor_api`/`openrouter`). No `HTTP-Referer`/`X-Title` headers.

**Why:** Operator wants to use an OpenRouter key; compose passes only listed variables, so the key never reached the containers.

**Alternative rejected:** a new client or SDK for OpenRouter (it is OpenAI-compatible); storing it as `openai_compatible` (needs a user-supplied base URL and treats the key as optional).

## 2026-12-25 — Switch-off semantics of the feature switches (E7-T3)

**What:** (1) Webhooks off: every `WebhookService` is built by `build_webhook_service` (`services/webhook_wiring.py`), which reads `settings.features`; `enabled` has no default any more. `fire_event` is a no-op (no events, rows or jobs, also from chat and quota) and `deliver` does not POST: the delivery row stays `pending`. The retry sweep now also claims `pending` rows older than 10 minutes, so they are sent once the switch is on again. (2) SSO off: orgs with `force_sso` stay blocked from password login (fail closed); the message says SSO is disabled on this server and to contact the administrator, instead of pointing at a 404 route. (3) Custom roles off: `RoleService.resolve_permissions` counts only built-in (`is_system`) roles, falling back to `membership.role` when none remain; custom assignments stay in the database and count again when the switch is on. (4) Schedules: `stamp` computes `next_run_at` from now, so after the switch was off for days a schedule runs once, not once per missed slot. (5) Agent versioning off: only the `/versions` routes are 404; snapshots are still written on update, so history has no gap. Also: `parse_features` is cached (unknown names warn once), and `PUT /orgs/{id}/retention` requires `org:manage`.

**Why:** A switch that is off must not leave side effects or silently weaken security settings the org chose.

**Alternative rejected:** letting `force_sso` orgs log in with a password while SSO is off (weakens an org security setting); ignoring custom-role grants only in the router (grants kept working).

## 2026-12-25 — Remove fine-tuning export, experiments, playbooks and placeholders (E7-T2/T4)

**What:** Deleted `POST /evaluation/export` (route, schema, `FineTuningExportService`), the unmounted experiments and playbooks routes/schemas/services/repositories/models, `ml/fine_tuning/`, `ml/experimentation/`, the placeholders `ml/agent/agent_factory.py` and `agent_executor.py`, `storage/model_storage.py`, their tests, the portal `training` and `experiments` pages, `ExportPanel`, the three API clients and the dead `API_ENDPOINTS` keys, and the `playbooks:*`/`fine_tuning:*`/`experiments:*` permission strings. README, PROJECT_STATE, architecture, api, CLAUDE.md and portal structure doc now describe the cut scope; switched features are marked optional with their `APEX_FEATURES` name. `PHASE_3_8_IMPL.md` moved to `planning/archive/`. No Alembic migration: no migration creates these tables and the models were never imported into `models/__init__.py`.

**Why:** Operator decision 2026-12-25: features without a user are removed, not hidden; deleted code stays in git history.

**Alternative rejected:** hiding them behind `APEX_FEATURES` (keeps untested dead code); porting the experiment comparator into evaluation (not asked; evaluation's suite compare stays as is).

## 2026-12-25 — Feature switches (`APEX_FEATURES`): schedules, webhooks, SSO, custom roles, agent versioning off by default; retention on

**What:** `Settings.features` (frozenset) is parsed from `APEX_FEATURES` by the pure `parse_features` (`core/features.py`): comma-separated, trimmed, lower-case; unknown names are logged and ignored. Known: `schedules, webhooks, sso, custom_roles, agent_versioning, retention`. Default `retention`; setting the variable replaces the default (`APEX_FEATURES=` = all off). `require_feature(name)` (`api/dependencies.py`) answers the plain `404 {"detail":"Not Found"}`; it gates the schedules, webhooks and roles routers, the SSO routes (`/auth/saml/*`, `/auth/sso`), the agent `/versions` routes and the two retention routes. Routers stay mounted; the 404 is the gate. `GET /api/v1/meta/features` is public and returns the sorted enabled set. The worker builds its periodic table with `periodic_jobs_for(settings.features)` (webhook sweep needs `webhooks`, schedule tick `schedules`, retention purge `retention`); `WebhookService(enabled=False)` makes `fire_event` a no-op, so no delivery rows or jobs are created while webhooks are off (handlers stay registered to drain jobs queued earlier). The portal reads `/meta/features` once (React Query, cached forever) and hides the sidebar entry, schedules card and version drawer, and renders not-found for the webhooks, roles and retention pages. Tests set `APEX_FEATURES` to everything in `tests/conftest.py`; `test_feature_switches.py` checks the defaults.

**Deliberately unchanged:** agent version snapshots are still written on every agent update while `agent_versioning` is off, so the history is complete if the switch is turned on later. Built-in owner/admin/member permissions come from membership and never go through the `/roles` router, so they work with `custom_roles` off. Nothing was removed (that is E7-T2). There is no SSO settings page in the portal today, so only the API is gated there.

**Alternative rejected:** including routers only when on (needs a restart and makes the OpenAPI schema depend on the environment); per-route flags in the portal (one cached query and two small components are enough).

## 2026-12-25 — CI installs the PostgreSQL client matching the service, so the restore drill runs

**What:** `backend-integration` installs `postgresql-client-16` from the PGDG apt repository (only that list is refreshed) and puts `/usr/lib/postgresql/16/bin` first on `PATH`; pytest runs with `-rsp` so skipped and passed tests are listed.

**Why:** `tests/integration/test_backup_restore_drill.py` skipped in CI (runner client missing or a different major than the `pgvector/pgvector:pg16` service), so `scripts/backup.sh`/`restore.sh` were never exercised against real Postgres.

**Alternative rejected:** run the drill inside the service container (would not test the scripts' local-client path that `BACKUP_DATABASE_URL` uses).

## 2026-12-25 · E8 review fixes: tracing wiring, OTLP privacy, readiness, atomic restore (E8-T5)
**Commit:** pending
**What:** Compose passes `OTEL_*`/`LANGFUSE_*` (+ `host.docker.internal` host-gateway) to `apex` and `apex-worker` in both files; the worker builds runtimes with its tracer. The generic OTLP export goes through `ScrubbingSpanProcessor` (SQL reduced to operation+table, exception events keep only the type, span status text dropped, URL userinfo/query/fragment stripped). Sampler is a plain `TraceIdRatioBased` (remote `traceparent` flags ignored). `setup_telemetry_safely` never raises; provider shutdown runs in a thread with a 5 s bound; OTLP exporters get a 10 s timeout. `/health/ready`: `embedding` is informational (`n/a`), db+migrations share one connection and a 2 s cache. The worker does **not** instrument SQLAlchemy at all (not even inside job spans): its 2 s poll would otherwise export a SQL root trace per poll; job-level spans come from the runtime/httpx. `LANGFUSE_SECRET_KEY` is a `SecretStr`; Basic auth over `http://` is refused except for local hosts and `host.docker.internal`. Langfuse Redis password via env; `AUTH_DISABLE_SIGNUP` documented. `restore.sh` runs `pg_restore --single-transaction --exit-on-error`; `backup.sh` verifies the temp dump with `pg_restore --list` before the atomic `mv`, only chmods a directory it created and rejects `?password=`. A real-Postgres drill test covers backup -> drop -> restore.
**Why:** the documented tracing steps did nothing, OTLP spans could carry SQL parameters, credentials and tokens, a missing embedding model blocked the worker start, and a failed restore left a half-restored database.
**Alternatives rejected:** scrubbing via a custom exporter wrapper (processor is the documented extension point and also covers the Langfuse copy); `ParentBased(..., remote_parent_*=ALWAYS_OFF)` (would drop traces of legitimately sampled internal callers; ratio per trace id is simpler); instrumenting SQLAlchemy in the worker only inside job spans (extra code for little value).

## 2026-12-25 · Log correlation and Docker health checks (E8-T1B, E8-T3B)
**Commit:** pending
**What:** `TraceContextFilter` adds hex `trace_id`/`span_id` to log records (only with a valid current span); `JsonFormatter` whitelists them. `request_id_middleware` uses the server span's trace id as request id when tracing is on and no sane `X-Request-ID` came in (E6 rule unchanged: a sane incoming id is honoured; tracing off keeps the UUID). The worker now sets up tracing (opt-in as for the API) and passes its tracer to the schedule tick's `ChatService`. API healthchecks (Dockerfile, both compose files) probe `/health/ready`; worker keeps E5's heartbeat check, which overrides the image HEALTHCHECK.
**Why:** one id across log line, error body and trace; unhealthy workers came from the image-level API probe.
**Alternatives rejected:** trace id always overriding an incoming `X-Request-ID` (breaks E6 client-supplied ids; the trace id is still in `trace_id`); `/health/live` for Docker (would report healthy with a dead DB).

## 2026-12-25 · Optional self-hosted Langfuse via OTLP (E8-T2B)
**Commit:** pending
**What:** `docker-compose.observability.yml` (extra `-f` file; Langfuse v3 web+worker, own Postgres/ClickHouse/Redis/MinIO, pinned tags, every secret `:?`-required, only web and MinIO bound to 127.0.0.1, vendor telemetry off). Settings `LANGFUSE_HOST/PUBLIC_KEY/SECRET_KEY` (unset); `langfuse_exporter_config` maps them to `{host}/api/public/otel` + Basic auth; `build_tracer_provider` adds a second processor behind `LLMSpanFilter` (only `apex.chat|run|tool`, `gen_ai.chat`). One WARNING if the host is not local. Docs in `deployment.md`.
**Why:** token/latency/tool view in a free self-hosted UI without a Langfuse SDK; nothing is sent unless all three values are set, and DB/HTTP spans (SQL text) never go to Langfuse.
**Alternatives rejected:** Langfuse SDK callback (extra dependency, second tracing path); reusing Apex's Postgres/Redis (coupling, and Langfuse needs its own ClickHouse/Redis settings anyway); Langfuse's upstream compose file as-is (default secrets, ports on all interfaces).

## 2026-12-25 · LLM tracing spans in the runtime (E8-T2)
**Commit:** pending
**What:** `apex.chat` (ChatService; org/agent/conversation ids, request usage = response usage), `apex.run` (RunResult usage, iterations), `gen_ai.chat` per model call in `_Caller` (model, provider, tokens, latency, attempts, error type), `apex.tool` per tool call (name, success). Pure attribute builders in `runtime/tracing.py`; attribute names from OTel GenAI plus Langfuse (`langfuse.session.id`, `langfuse.trace.tags`, `langfuse.observation.type`, ...). The tracer is injected into `build_runtime`/`LangGraphRuntime`/`ChatService` (default no-op); the chat route takes it from `app.state.tracer_provider`.
**Why:** latency/token/tool visibility with no Langfuse SDK and no global state; nothing is emitted unless E8-T1 tracing is on. No prompts, completions, tool args/results or URLs go into spans; errors record the exception type only (messages can echo user text).
**Alternatives rejected:** langchain callback/OpenInference auto-instrumentation (captures content by default, extra dependency); global `trace.get_tracer` at module level (hidden state).

## 2026-12-25 · OpenTelemetry tracing for API, DB and httpx, off by default (E8-T1)
**Commit:** pending
**What:** `apex/core/telemetry.py` (`build_tracer_provider`, `setup_telemetry`, `shutdown_telemetry`), settings `OTEL_EXPORTER_OTLP_ENDPOINT` / `OTEL_SERVICE_NAME` / `OTEL_SAMPLE_RATIO`, FastAPI + SQLAlchemy + httpx instrumentation; `/health*` and `/ready` excluded; SQL statements but no bound parameters, bodies or headers.
**Why:** latency visibility per request across DB and outgoing HTTP with a self-hosted collector. With no endpoint nothing is installed, so no data leaves the host unless opted in. The provider is passed to each instrumentor instead of set globally, so tests and the app never share hidden state. Installed at import time in `main.py` because Starlette forbids adding middleware inside lifespan.
**Alternatives rejected:** `opentelemetry-instrument` auto-instrumentation wrapper (enables everything, global, harder to guarantee off-by-default); SQLCommenter (would leak trace context into SQL text).

## 2026-12-25 · Real health and readiness endpoints (E8-T3)
**Commit:** pending
**What:** `apex/api/health.py`: `GET /health/live` (no dependencies) and `GET /health/ready` (db, redis, embedding, migrations, startup checks run concurrently, 2 s each; 200 `ok` / 503 `unavailable`, values `ok|error|n/a`, no exception text in the body, errors logged by type). Migration heads are read once in the lifespan from `apex/migrations` and compared with `alembic_version`. `/health` and `/ready` unchanged.
**Why:** `/ready` was only a startup flag; orchestrators need to know whether DB, migrations and the embedding model are actually usable.
**Alternatives rejected:** making `/ready` an alias (its `ready`/`starting` bodies differ from the new shape); computing heads per request (disk reads on every probe).

## 2026-12-25 · Backup/restore scripts and restore drill (E8-T4)
**Commit:** pending
**What:** `scripts/backup.sh` / `scripts/restore.sh` (pg_dump custom format, retention, `--yes` guard, `pg_restore --list` check), bundled-stack or `BACKUP_DATABASE_URL` mode, documented drill in `docs/deployment.md`, fake-binary unit tests.
**Why:** no backup tooling existed; one Postgres dump now covers all durable state (Redis only holds counters/short-lived tokens). URLs with embedded passwords are rejected so secrets never appear on a command line.
**Alternatives rejected:** off-host upload/encryption built into the script (data leaves the host, key management is the operator's); `pg_dumpall` (needs superuser, restores more than Apex).

## 2026-12-25 · Dependency audit findings cleared (pip-audit + osv-scanner)

**What:** `poetry.lock`: `httpx2`/`httpcore2` 2.18.2, `filelock` 4.7.0, `setuptools` 84.2.1, `fsspec` 2026.9.0 (via `poetry update`, no pin needed). `local-embeddings` extra: `torch` 2.16.0 (cpu index on linux/win), `sentence-transformers >=5.6.0`, and `transformers >=5.10.0,<6` as an optional dep in the extra, so it resolves to a stable release (5.27.1) instead of 5.0.0rc3. Portal: `postcss ^8.5.23` with an `overrides` entry (`$postcss`) that also replaces the 8.4.31 copy bundled by next; `minimatch` override `^11.0.8`; `vite` 5 -> 6.4.6 (also brings esbuild 0.25).

**Why:** the new dependency-audit workflow reported 76 (apex) + 16 (portal) osv findings and 3 pip-audit hits. vite is only used for the widget bundle (`build:widget`); lint, type-check, build and build:widget pass on vite 6, so the major was low risk.

**Alternatives rejected:** leaving vite 5 as an accepted dev-only risk (the upgrade was small); pinning `httpx2` directly (a plain update of the lock was enough).

## 2026-12-25 — Dependency audit workflow (pip-audit + osv-scanner)

**What:** `.github/workflows/dependency-audit.yml` runs on push to `main`, weekly and on demand: `pip-audit` on the Poetry export (main + dev groups, what images and CI install) and `osv-scanner` on `apex/poetry.lock` and `portal/package-lock.json` (whole locks, including optional extras and dev tools). Not on pull requests and not a required check.

**Why:** new advisories appear without code changes; monthly Dependabot runs leave gaps. Keeping it off PRs keeps CI cost down.

**Alternative rejected:** a required PR check (every PR would pay for it and fail on advisories unrelated to the change).

## 2026-12-25 · E6-T10: review findings — no secrets in logs, no internal text, auth hardening, upload limits

**What:** (1) The 422 handler logs only `loc:type` per error and returns `detail` (loc/msg/type, no `input`/`ctx`/`url`) plus `request_id`; the raw body is no longer printed, logged or echoed. (2) Services raise `ValidationError` (same 400 and text) instead of `ValueError` for deliberate messages (chat, tool, model-ref, schedule); routes drop `except ValueError: detail=str(e)` (chat routes re-raise `DomainError` before the generic 500). Webhook test failure returns a generic 502 + request id; detail is logged redacted. Uploads return "Could not parse file '<name>'." and log the parser text. (3) `redact_secrets` keeps canonical UUIDs and masks `scheme://user:pass@host`; the DSN scrubber is one function (`redact_url_credentials`) shared with `job_policy.sanitize_error`; `core/database.py` logs redacted text; provider/runtime errors log without traceback (`log_exc_info`). (4) JWT: require `exp`/`iat`/`sub`, 30 s leeway, tz-aware timestamps. Login verifies an unknown email against a random dummy hash. (5) `to_asyncpg_url` normalises `postgresql://`/`postgres://` for Alembic. (6) Uploads: per-file declared `size` is checked before reading, PDF pages capped (`MAX_PDF_PAGES`, 500), pypdf runs in `asyncio.to_thread`. (7) Suite compare overall averages the 2-decimal per-item values again (E6-T4 promise). (8) compose passes `LANGSMITH_TRACING` from `.env`; CORS exposes `X-Request-ID`; dev group `pytest ^9.0.3`, `pytest-asyncio ^1.3.0` (0.24 caps pytest <9).

**Why:** A failed login wrote plaintext passwords to the logs; exception text (hosts, parser internals) reached clients; UUIDs were redacted from logs; token and timing gaps; huge/many-page PDFs.

**Left as is:** E6-T9's phone regex still ignores unseparated 10-digit runs: deliberate (IDs/order numbers were false positives), see the E6-T9 entry.

**Alternatives rejected:** Keeping `ValueError` and sanitising in routes (cannot tell deliberate from accidental ValueErrors); rejecting over-long PDFs instead of truncating.

## 2026-12-25 — Dependabot re-enabled: monthly grouped updates, majors as tasks

**What:** `.github/dependabot.yml` turns version updates back on after the E6-T7 upgrade chains: monthly, one minor/patch group per ecosystem (pip, npm, actions, docker), low PR limits, 7-day cooldown on new releases, majors ignored (done as their own tasks), grouped security updates for pip and npm.

**Why:** the E6-T7 triage (345 alerts) is worked off; without updates the alerts come back. Monthly groups keep CI runs low (every PR runs the full CI).

**Alternative rejected:** weekly schedule with limit 5 (the triage report's proposal) — up to several CI runs a week per ecosystem.

## 2026-12-25 — E6-T5B: thin agents routes
**What:** `routes/agents.py` (631 → ~300 lines) imports no repositories and has no SQL. Dependency builders moved to `api/v1/agent_providers.py` (`AgentServiceDep`, `WebhookServiceDep`, `PublicTokenServiceDep`, `OrgId`, `UserId`, `Principal`); ORM→response functions `agent_response`, `agent_version_response`, `public_token_response` in `api/v1/mappers.py`; default-agent lookup and set-default (`AgentRepository.get_default/set_default`, `AgentService.get_default_agent/set_default_agent/list_agents_with_tools`) and new `AgentPublicTokenService` replace the inline queries. Route `HTTPException`s became `NotFoundError`/`ValidationError` with identical status and message (service `ValueError`s are wrapped as `ValidationError(str(e))`, still 400); error bodies now also carry `request_id`. Endpoint paths and success shapes unchanged.
**Why:** E1 pattern; handlers validate, delegate, map.
**Alternatives rejected:** making `AgentService` raise `DomainError` for its `ValueError`s (other callers and unit tests rely on `ValueError`); adding token methods to `AgentService` (separate small service keeps its constructor unchanged).

## 2026-12-25 — E6-T5: thin auth routes
**What:** `routes/auth.py` (848 → ~250 lines) holds no SQL, Redis or business logic. New `services/auth_service.py` (`AuthService`: register, login incl. rehash and forced-SSO check, refresh rotation, switch-org, invite, accept-invite, SSO provisioning/config; returns an `AuthSession` dataclass), `services/auth_tokens.py` (`RefreshTokenStore`, `LoginThrottle`; same Redis keys/TTLs, built from `app.state.redis`, no-op when Redis is None), `repositories/user_repository.py` (`UserRepository`, `MembershipRepository`), `SsoConfigRepository.get_forced`, `get_auth_service`/`get_current_user`/`AuthServiceDep`/`CurrentUser` in `api/providers.py`, response mapping in `api/v1/mappers.py`. New `DomainError` subclasses `AuthenticationError` (401), `ForbiddenError` (403), `TooManyRequestsError` (429), `ServiceUnavailableError` (503) replace the route `HTTPException`s with identical status and message; error bodies now also carry `request_id` (domain handler). Token and relay-state formats unchanged. `test_login_rehash.py` now drives `AuthService.login`.
**Why:** E1 pattern; handlers validate, delegate, map.
**Alternatives rejected:** service raising `HTTPException` (breaks the layering rule); one Redis helper module-level functions (hidden global access, hard to inject).

## 2026-12-25 — E6-T4: thin evaluation routes (whole module)
**What:** `routes/evaluation.py` (1031 → 485 lines) no longer imports repositories or holds logic. New `services/evaluation_catalog_service.py` (`EvaluationCatalogService`: judge configs, saved conversations, test suites, run/score reads, judge-snapshot resolution, pure `aggregate_trends`/`overall_scores`), `api/v1/evaluation_providers.py` (`CatalogDep`, `EvaluationServiceDep`, `OwnedRun`, `OrgId`, `RequiredStore`, `WeakSpotServiceDep`), ORM→response functions in `api/v1/mappers.py`. Old 404/400 `HTTPException`s became `NotFoundError`/`ValidationError` with identical status and message; the 503 (no conversation store) stays an `HTTPException`. `enqueue_evaluation_run` calls and the `AgentRuntime` dependency are unchanged (the runtime now comes in via `get_evaluation_service`).
**Why:** same E1 pattern; handlers become validate/delegate/map.
**Alternatives rejected:** growing `EvaluationService` (the worker builds it with run execution deps only); moving enqueue into the service (E5-T3 replaces it).

## 2026-12-25 — E6-T3: no internal error text in API responses
- **What**: `X-Request-ID` middleware (`api/middleware.py`; caller value accepted if `[A-Za-z0-9._-]{8,64}`, else UUID) stores `request.state.request_id`, echoes the header, and adds `request_id` to the global, DB and domain error bodies and to log records (`RequestIdFilter`). New `core/error_safety.py`: `redact_secrets` (Bearer, `sk-`, query-string keys, long tokens) for logs and `safe_error_message` (generic text per class: rate limit, unavailable, timeout, auth/config, other). `ChatService` now raises `ValueError(<generic>)` (still 400) and stores the generic text in `ChatEvent.error_message`; evaluation `error_message` (judge failures, worker) stores the generic text; `routes/chat.py` 500 and SAML metadata 500 return a generic detail with the request id; SAML assertion 401 returns a fixed message (library text is not client-safe). `LANGSMITH_TRACING=false` set in both compose files and `.env.example`.
- **Why**: provider SDK text can carry URLs and key fragments; no request id existed to correlate.
- **Rejected**: moving all `HTTPException(400, str(e))` sites to `ValidationError` (those carry intended messages; out of this task's scope); a new exception class for provider failures (would change the 400 status contract).


## 2026-12-25 — E6-T7G: zod 3 → 4.6, @hookform/resolvers 3 → 5.9 (portal)
**What:** `zod` `^3.22.4` → `^4.6.7`, `@hookform/resolvers` `^3.3.4` → `^5.9.2`. `z.ZodIssueCode.custom` (deprecated) → `"custom"` in connections page. Zod 4 changed default messages for `.min()/.max()` on numbers, so the displayed ones (max_iterations, temperature, max_tokens in agent new/edit) now pass the old zod 3 wording explicitly.
**Why:** close Dependabot alerts; keep user-visible validation text unchanged.
**Alternatives rejected:** accepting the new default wording (silent UI text change).

## 2026-12-25 — E6-T7C: pypdf 4.3.1 → 7.4.2
**What:** `pypdf` `^4.0.0` → `^7.0.0` (locked 7.4.2). `file_parser.py` needed no change (`PdfReader`, `pages`, `extract_text` unchanged; all failures already map to `ValueError`). Added `tests/unit/utils/test_file_parser_pdf.py` (plain, multi-page, encrypted, garbled, truncated PDFs built in-memory).
**Why:** close Dependabot alerts on the user-upload PDF parser.
**Alternatives rejected:** committing binary PDF fixtures (generated bytes are reviewable and tiny).

## 2026-12-25 — E6-T7B: FastAPI 0.168 / Starlette 1.11 / python-multipart 0.0.37
**What:** `fastapi` `^0.115` → `>=0.168.4,<1.0` (locked 0.168.4, starlette 0.46.2 → 1.11.2, satisfies >=1.3.1), `python-multipart` `^0.0.9` → `>=0.0.31` (locked 0.0.37). `cryptography` was already a direct dep (`^51.0.1`, from E6-T1). Replaced deprecated Starlette status names `HTTP_413_REQUEST_ENTITY_TOO_LARGE`→`HTTP_413_CONTENT_TOO_LARGE` and `HTTP_422_UNPROCESSABLE_ENTITY`→`HTTP_422_UNPROCESSABLE_CONTENT` (same numeric codes).
**Why:** close Dependabot alerts; FastAPI 0.115 capped starlette <0.47.
**Also:** `ChatService` now awaits `webhook_service.fire_event` instead of `asyncio.create_task`; the task shared the request DB session, and newer FastAPI runs the `get_db` commit right after the response, so both hit asyncpg at once ("another operation is in progress"). `fire_event` only enqueues and swallows errors.
**Rejected:** staying on the newest FastAPI that supports starlette 0.x (leaves starlette alerts open).

## 2026-12-25 — Reject the test-only `mock` provider when a Connection/ModelRef is saved (E6-T8)

**What:** `ConnectionService.create/update_connection` and `ModelRefService.create/update_model_ref`
call `ensure_provider_allowed` (via `ensure_connection_provider_allowed`) on the connection's
`provider` and `connection_type` and raise `ValidationError` (HTTP 400) outside `environment == "test"`.
Chat routes already map
the resulting `ValueError` to 400; pinned by a unit test.

**Why:** `mock` could be saved in production and only failed at chat time.

**Alternative rejected:** a schema-level validator on `ConnectionCreate` (would not cover ModelRef
or legacy rows, and would couple schemas to runtime settings).

## 2026-12-25 — E6-T7F: portal axios / form-data / follow-redirects
- **What**: `portal/package.json` axios range `^1.6.7` -> `^1.22.0` (lock resolves axios 1.23.0, form-data 4.0.7, follow-redirects 1.16.3); lint, type-check, build pass.
- **Why**: the range allowed vulnerable axios; the floor now guarantees patched axios and its transitive form-data (>=4.0.6) and follow-redirects.
- **Rejected**: overrides for the transitive deps — unnecessary once the axios floor is raised.

## 2026-12-25 — E6-T7E: portal lockfile refresh (dev/build tools)
- **What**: `npm audit fix` (no --force) in `portal/`; added override `@typescript-eslint/typescript-estree > minimatch ^10.2.4` (lint, type-check, build pass).
- **Why**: clear cross-spawn, js-yaml, glob, brace-expansion, flatted, picomatch, browserslist, nanoid, source-map-js, lodash, postcss (top-level) alerts; minimatch 9.x has no patched release.
- **Remaining**: vite 5.4.21 (latest 5.x; fixes need >=6.4.6, separate task) and its esbuild 0.21.5; next's nested postcss 8.4.31 (needs next 16); zod 3 (fix needs zod 4, breaking).
- **Rejected**: `--force` (vite 8, next 16, zod 4 majors).
## 2026-12-25 — E6-T7A: Python lock-only security bumps
**What:** `poetry update` of anyio 4.12.1→4.16.0, urllib3 2.6.3→2.8.1, lxml 6.0.2→6.2.1, dnspython 2.8.0→2.9.2, mako 1.3.10→1.4.3, idna 3.11→3.22, requests 2.32.5→2.34.2, python-dotenv 1.2.1→1.2.4, pydantic-settings 2.12.0→2.16.4, pygments 2.19.2→2.21.1 (transitive: typing-extensions 4.15.0→4.16.0). certifi (2026.11.20) and pytest (8.4.2) unchanged: certifi is already the latest on PyPI, so the triage "fix" version was just lower than installed; pytest 9 would need widening `^8.0.0`, out of scope. No `pyproject.toml` change; anthropic/langsmith/langgraph-sdk/httpx2/httpcore2/meteorjson untouched.
**Why:** close Dependabot alerts with minimal, lock-only risk.
**Rejected:** widening pytest to ^9 here (separate task).

## 2026-12-25 · Tighter PII phone regex (E6-T9)

**What:** `_PHONE_RE` now needs a leading `+`, a parenthesised area code, or separators between digit groups; bare digit runs (build/order numbers, `20241225`) no longer match. `scan_regex` drops phone spans overlapping a card or SSN span, so those are labelled only as card/SSN.

**Why:** The old pattern flagged SSNs, card numbers and 8-digit numbers as phones.

**Alternatives rejected:** Presidio (E6-T6 decision: keep regex); a phone library (new dependency for a guardrail heuristic).

## 2026-12-25 · PyJWT + pwdlib (argon2) with rehash on login (E6-T1)

**What:** `core/security.py` uses PyJWT (same claims, HS256, expiry; `jwt.PyJWTError` caught) instead of python-jose, and pwdlib `PasswordHash((Argon2Hasher(), BcryptHasher()))` with default parameters for user passwords. New hashes are argon2; `login` uses `verify_and_update_password` and stores the argon2 rehash when the stored hash is bcrypt. API keys and agent public tokens stay on bcrypt (`hash_token`/`verify_token_hash`, not rehashed). `python-jose` (and its `ecdsa`/`rsa`/`pyasn1`) and the unused `passlib` are removed; `cryptography` is now declared directly (Fernet used to get it via jose's extra); `bcrypt` stays. No bulk rehash: existing hashes upgrade on next login.

**Why:** python-jose has a critical Dependabot alert with no patched version, and `ecdsa` has none either; passlib is unmaintained and unused. Argon2 is the current default for password storage.

**Alternatives rejected:** Moving token hashes to argon2 (they are high-entropy, checked rarely, and existing rows must keep verifying); a migration rehashing all users (impossible without plaintext; no real users); custom argon2 cost parameters (operator chose defaults).

## 2026-12-25 · Alembic runs on asyncpg; psycopg2-binary removed (E6-T2)

**What:** `migrations/env.py` uses Alembic's async pattern (`async_engine_from_config`, `connection.run_sync(do_run_migrations)`, `asyncio.run`) with the app's `postgresql+asyncpg://` URL; offline mode is unchanged. The connection retry now catches SQLAlchemy `OperationalError`/`OSError` instead of psycopg2 classes. `psycopg2-binary` is removed from `pyproject.toml` and `poetry.lock`.

**Why:** One DB driver (asyncpg) to maintain and ship; no libpq/binary wheel.

**Alternatives rejected:** psycopg 3 as the sync driver (still a second driver).
## 2026-12-25 — E4-T8: feature-review fixes (KB scope, external-db embedding, embed job, model change)
- **What**:
  - *Scope*: `ApexVectorStore` builds every filter with `_scoped_filter` (scope applied last; `knowledge_base_id`/`organization_id`/`document_id` dropped from LLM `metadata_filters`) and raises `ValueError` for an empty scope (vector, hybrid, multi-KB with no ids). `AgentService._sync_kb_tools` now requires each KB to belong to the caller's org (it used to create a tool for any KB id). Other paths checked: knowledge routes (`OwnedKnowledgeBase`), `ToolService.create_tool` (KB org check), chat/RAG tools (KB ids come from the agent's tools, which are org-scoped), eval harness (own KB id).
  - *Deploy*: `docker-compose.external-db.yml` gets the `embeddings` TEI service and the embedding env block on API and worker. Default `embedding_provider` is now `openai_compatible` (model `BAAI/bge-small-en-v1.5`, base URL `http://localhost:8080/v1`), matching compose; `local` still works with the `local-embeddings` extra and fails with an explicit message otherwise.
  - *Embed job*: transient errors (transport, timeout, 5xx/408/425/429, lost DB connection; `services/embedding_errors.py`) are re-raised so the queue retries; permanent errors and the final attempt mark documents `failed`. The handler marks still-`processing` documents `failed` on the final attempt even for setup errors, and a missing KB marks them `failed`. Vector ids are `uuid5(document row id, chunk_index)`, so a retry upserts instead of duplicating. `status_message` is a generic text per error class (detail is logged). The worker shares one embedding service + vector store (`lazy_worker_deps`) across handlers.
  - *Model change*: `embedding_meta` table (migration `b4e9a1c7d205`) records the model of stored vectors (first successful embed; `reembed --all` overwrites). API and worker log a warning at startup on mismatch, naming `python -m apex.cli.reembed`.
  - *Nits*: `rag_mode` validated in `ToolCreate`/`ToolUpdate` (422); duplicate import removed; scikit-learn/numpy are already main deps and `poetry.lock` content-hash matches `pyproject.toml`; lock-rewrite warning for `a7c1e4f2b9d3` documented.
- **Why**: A prompt-injected self-querying filter could read another org's KB; the external-db stack could not embed; TEI cold starts permanently failed uploads; retries duplicated vectors; a silent embedding-space change after the default model switch.
- **Rejected**: keeping `local` as default with a startup check (the image never has the extra, so compose-first default is `openai_compatible`); a per-KB model column (the model is global config, one row suffices); failing startup on model mismatch (would block rollouts that re-embed afterwards).

## 2026-12-25 — E4-T7: documents are embedded by the worker (`embed_documents` job), not the API process
- **What**: Upload enqueues an `embed_documents` job (`jobs/enqueue.py::enqueue_embed_documents`) in the same transaction as the chunk rows; `KnowledgeService.ingest_documents` takes an async `enqueue_embedding` callback and commits once. The handler (`jobs/handlers.py::make_embed_documents_handler`) wraps `finalize_embeddings_for_documents`; `document_ingestion_tasks.py` and the `BackgroundTasks` parameters are gone. `documents.status` lifecycle unchanged. `sentence-transformers`/`torch` are now an optional `local-embeddings` extra (lazy import in `HuggingFaceProvider`), so the API image no longer installs torch; the default compose setup uses `openai_compatible` (TEI). The knowledge contract test and `kb_with_docs` fixture run the registered handler via the job repository instead of polling a background task.
- **Why**: A crash between commit and the in-process task left chunks `processing` forever; model loading/embedding belongs in the one worker process; the image drops ~GB of torch and the critical sentence-transformers alert.
- **Rejected**: keeping BackgroundTasks as a fast path (two code paths, no crash safety); deleting the local provider entirely (still useful for offline dev via the extra).

## 2026-12-25 — E4-T6: retrieval-only knowledge tool (`rag_mode`), default unchanged

**What:** `tool.config["rag_mode"] = "generate" | "retrieve"` (read in `rag_tool_service.py` next to
`rag_template`; the merged `search_knowledge_bases` tool takes the first non-empty value among its
tools). `retrieve` returns JSON `{"passages": [{document, chunk_id, score, content}]}` and makes no
`AnswerChain` call. `generate` is unchanged (answer + `[Sources: ...]`) and **stays the default**;
the E2 chat contract test is untouched. The optional `QueryParser` model call stays in `retrieve`
mode (it only builds metadata filters, off by default). Unknown values raise `ValueError`.
Harness: `python -m apex.evals.retrieval --rag-modes --agent-provider P --agent-model M [--judge-*]`
(`evals/retrieval/rag_modes.py`) runs the labeled questions through both modes (tool call + agent
final answer, LLM yes/no judge against the gold chunk) and reports accuracy, mean latency and total
tokens from `ModelClient.usage()` (agent+tool only, judge excluded).

**Why:** the tool's own generation is a second model call per lookup; passing passages lets the
agent answer itself. **Usage effect:** usage is summed over all model calls of a request (E3-T10),
so `retrieve` lowers a request's `usage` and quota consumption by the generation call.

**Comparison (operator-run, real model not available to the worker):**

| mode | accuracy | mean latency (s) | total tokens |
|------|----------|------------------|--------------|
| generate | TBD | TBD | TBD |
| retrieve | TBD | TBD | TBD |

Default is unchanged pending these numbers; flip it (and update the chat contract test replies to
`[tool_call, final answer]`) only after they are recorded.

**Alternatives rejected:** flipping the default now (no numbers); dropping generate mode (needed
for comparison); a global setting instead of per-tool config.

## 2026-12-25 — E4-T5: optional reranker (off by default)

**What:** `apex.rag.rerank` (`TEIReranker` → TEI `POST /rerank`, pure `rerank_results`). `ApexVectorStore` takes an optional `reranker`: when set and a `query_text` is given it fetches `max(k, RERANK_TOP_N)` fused candidates, reranks the top N by cross-encoder score and returns `k` (tail keeps fused order). Any reranker error (HTTP, timeout, malformed response) logs a warning and returns the fused order; search never fails. Settings `RERANKER_ENABLED=false`, `RERANKER_BASE_URL`, `RERANKER_MODEL=BAAI/bge-reranker-base`, `RERANK_TOP_N=20`. Compose service `reranker` is under profile `reranker` (not started by default; `apex` does not depend on it), so docker-smoke is unaffected. Harness: `--rerank` flag.
**Why:** cross-encoders can improve top-k precision at no API cost. **Default stays off** because rerank-vs-no-rerank harness numbers (BASELINE.md "Reranker vs no reranker") are TBD: they need the real embedding model and a running reranker, which could not be run here; per the operator decision no default flips on numbers we cannot produce. An operator-run comparison should justify enabling it.
**Alternatives rejected:** Reranking inside `PgVectorStore` (would not cover the memory store or the multi-KB merge); in-process cross-encoder (re-adds torch/sentence-transformers to the image); failing the search on reranker errors (an optional step must not reduce availability).

## 2026-12-25 — E4-T4: hybrid search (full-text + vector, RRF)

**What:** Migration `a7c1e4f2b9d3` adds `vector_embeddings.content_tsv`
(`GENERATED ALWAYS AS (to_tsvector('english', content)) STORED`) with a GIN index.
`PgVectorStore.hybrid_search_with_score` runs a `websearch_to_tsquery` query and the cosine query
(same JSONB `metadata @>` scope, OR-ed per KB for multi-KB), and merges them with the pure
`apex.rag.reciprocal_rank_fusion` (k=60). `SEARCH_MODE=vector|hybrid` (default `vector`) is read by
`ApexVectorStore`; the memory store keeps vector-only search and logs once when hybrid is requested.
The retrieval harness takes `--search-mode`.

**Why:** exact terms (product codes, names) are weak spots of embeddings; full-text catches them
with no extra service. Default stays `vector` until the harness has been run with the real model
(operator decision); hybrid-vs-vector numbers in BASELINE.md are TBD.

**Caveats:** adding a stored generated column rewrites `vector_embeddings` under a lock — plan a
window on large installs. `english` vs `simple` config is untested against the harness.

**Alternatives rejected:** a tsvector on `documents` (includes processing/failed rows, not what is
searched); an org parameter (the vector table has no org column; org scoping stays in the API
layer); SQL-side RRF (the pure Python function is unit-testable).



## 2026-12-25 — E4-T3: self-hosted embedding service (TEI + bge-small), re-embed CLI

**What:** `docker-compose.yml` gets an `embeddings` service (`ghcr.io/huggingface/text-embeddings-inference:cpu-1.10`, `BAAI/bge-small-en-v1.5`, 384 dims, `embeddings_cache` volume, `/health` check). Compose and `.env.example` default to `EMBEDDING_PROVIDER=openai_compatible` at `http://embeddings:8080/v1` (TEI serves `/v1/embeddings`, verified in its `router/src/http/server.rs`). `EMBEDDING_QUERY_PREFIX` (bge instruction) is applied by `EmbeddingModel.embed_query` only, never to documents. `python -m apex.cli.reembed --kb <id>|--all` deletes a KB's old vectors, resets its `documents` rows to `processing` (committed), then re-embeds; failures leave rows `failed`. The settings default stays `local` (tests, non-compose runs).

**Why:** free, one model load shared by API and workers, no sentence-transformers in the request path. bge-small and MiniLM are both 384-dim so no migration, but vector spaces differ: re-embedding existing KBs is a required one-time operator step. `apex` has no `depends_on` on `embeddings` so `docker-smoke` and `/health` never wait for the model download (T2 makes startup tolerate an unreachable service).

**Alternatives rejected:** Ollama (TEI has the OpenAI route, so no fallback needed); `depends_on: service_healthy` (blocks smoke on a download); a data-preserving migration (no real tenants); prefix baked into the client default (would corrupt non-bge models).

## 2026-12-25 · Labeled retrieval eval set and recall@k harness (E4-T1)

**What:** New package `apex.evals.retrieval` (`python -m apex.evals.retrieval [--store memory|pgvector] [--embedding configured|fake] [--write-baseline]`): 12-document synthetic corpus (36 chunks, exact codes/names plus paraphrases), 51 questions labelled by stable chunk keys `source#chunk_index`, recall@1, recall@5 and MRR printed as JSON with embedding model, provider, store and `search_mode`. `--write-baseline` refuses `--embedding fake`. The pgvector run is a `retrieval_eval` pytest marker (`tests/integration/evals`), excluded from the default run via `addopts`. `BASELINE.md` holds the real all-MiniLM-L6-v2 numbers on the memory store. No defaults changed.

**Why:** Every E4 retrieval change must be accepted on numbers. Labels use chunk keys because vector ids are random UUIDs per ingest. The harness ingests through the same embedding service and `ApexVectorStore.add_documents(..., knowledge_base_id=...)` as `finalize_embeddings_for_documents`, without needing a database.

**Alternatives rejected:** Labelling by vector id (changes every ingest); driving `KnowledgeService` itself (needs Postgres, not available on the worker box or for a fast local run); allowing baselines from fake embeddings (hash vectors say nothing about recall).

## 2026-12-25 — E4-T2: OpenAI-compatible embedding backend
**What:** `EMBEDDING_PROVIDER=openai_compatible` calls `POST {EMBEDDING_BASE_URL}/embeddings` (optional `EMBEDDING_API_KEY`, `EMBEDDING_QUERY_PREFIX` reserved for T3) with batching, timeout and retry on transport errors/408/429/5xx. `local` is the new default name; `huggingface` stays an alias. Every response is length-checked against `EMBEDDING_DIMENSION`; the API lifespan probes once: a mismatch fails startup, an unreachable service only logs a warning and is retried lazily. `create_embedding_service_from_settings` is now cached per settings, so uploads/worker reuse one instance.
**Why:** Self-hosted embeddings without the in-process model; wrong-length vectors would corrupt pgvector; `/health` and docker-smoke must not depend on the embedding container.
**Rejected:** failing startup on any probe error (couples API readiness to the embedding service); a new app-state-only instance (upload tasks run outside requests).

## 2026-12-25 — gitleaks on pull requests scans only the PR's commits

**What:** `security.yml` runs `gitleaks git . --log-opts="origin/<base>..HEAD"` on `pull_request`; push to `main` and manual runs keep the full-history scan. `.gitleaksignore` lists one false positive (fake token in the E6-T3 redaction test, commit `ad57dc43`).

**Why:** with `fetch-depth: 0` the full scan reads every branch, so one flagged commit on any task branch failed gitleaks on every open PR, including PRs that do not contain it.

**Alternative rejected:** keep full scans on PRs and allowlist each false positive as it appears (every such commit blocks all PRs until listed).

## 2026-12-25 — E5-T6: lease renewal and claim-before-run for job work

- **What**: (1) `run_one` runs a lease-renewal task next to the heartbeat: `extend_lease()` every `LEASE_SECONDS/3`, cancelled in `finally`; a renewal that finds the job no longer `running` for this worker logs a warning. (2) `schedule_tick` lists due ids, then per schedule locks the row (`FOR UPDATE SKIP LOCKED`, still due?), stamps `next_run_at` and **commits before the agent runs**; the agent runs in its own session, so one failure neither rolls back other stamps nor poisons a shared session. (3) `get_due_retries` locks rows `SKIP LOCKED` and pushes `next_retry_at` 5 min ahead in the same transaction; the sweep commits that claim before POSTing (`mark_*` overwrite it). (4) Crash-reset path **removed** (`needs_reset`, `reset_reclaimed_run`): "running" was only flushed, so a crash rolls the run back to `pending` and the retry just works. In its place `EvaluationService.execute_run` claims with `UPDATE ... WHERE status='pending'` (`claim_pending`), so a second worker (lost lease) blocks on the row lock and then skips. (5) Jobs: indexes `(type, created_at)` and `organization_id`; daily `jobs_purge` deletes `succeeded`/`dead` jobs older than `JOBS_RETENTION_DAYS` (14). (6) `retention_worker.run_once` processes all orgs, then raises if any failed (job retries with backoff). (7) `jobs.last_error` is redacted (URL credentials, key-like tokens) and cut to 2000 chars. (8) Worker compose: `exec`, `stop_grace_period: 60s`, `depends_on` healthy `apex` (runs migrations); unused `apex.jobs.worker.main` removed.
- **Why**: without renewal any job over 5 min was re-run by a second worker (duplicate scores/cost/schedules); the tick and sweep held no locks, so crashes and overlapping workers repeated side effects. Horizontal scaling of the worker is only valid with these claims.
- **Rejected**: persisting "running" with a commit inside the service (layering: the caller owns the transaction, and it would leave runs stuck in `running` after a crash, which needs the reset path); a `claimed_at` column for webhook deliveries (pushing `next_retry_at` needs no migration); long-lived advisory locks for the tick (hold a connection across the agent call).

## 2026-12-25 — E5-T5: review fixes for the job worker
- **What**: webhook events (`fire_event`) in chat, evaluation, monitoring and the agent-update route are awaited instead of `asyncio.create_task`; they only write delivery rows and enqueue a job on the caller's session, so the delivery job commits with the schedule tick / request transaction. The worker heartbeat is beaten by a background task while a job runs. `apex-worker` gets `SECRET_KEY`/`HF_TOKEN` in both compose files. Docs now say jobs live in the Postgres `jobs` table; stale ruff ignores removed.
- **Why**: a detached task used the tick's AsyncSession after commit/close (lost delivery, double firing); the 60 s healthcheck failed during long jobs; the worker could not decrypt webhook secrets.
- **Rejected**: no webhook service for scheduled runs (drops `conversation.ended` events); a fresh session per detached task (still unawaited, lost on shutdown).


## 2026-12-25 — Conversation state moves to Postgres; the Redis client is created unconditionally (E5-T4)

**What:** New `conversation_states` table (unique `(principal, conversation_id)`, indexes on `last_activity_at` and
`agent_id`, FK to `agents` with cascade) and `PostgresConversationStateStore`, which keeps the
`get/set/delete/delete_all_for_principal` interface and opens its own short transactions from the session
factory (the store lives for the whole app, not per request). Rows older than `conversation_state_ttl_seconds`
count as missing and every write resets the clock (sliding, as Redis TTL did); the hourly
`conversation_state_cleanup` periodic job deletes them. `CONVERSATION_STATE_BACKEND` defaults to `postgres`
(config, both compose files, `.env.example`); `memory` stays for tests and local dev. The Redis store and
the Redis SCAN purge are removed; retention now runs a SQL delete of `conversation_states` joined to the
policy org's agents (the Redis purge had no org namespace and deleted other orgs' state). The API lifespan
creates `app.state.redis` unconditionally (`None` if Redis is unreachable), since rate limits, login lockout,
refresh tokens, quotas and `/health` need it. `process_evaluation_job` and the retention handler/`run_once`
lost their `redis` argument; the evaluation routes read `app.state.conversation_state_store`. Existing Redis
conversation state is dropped (no real users).

**Why:** Redis was a single point of loss for chat history (restart = lost conversations) and only existed to
host this state; Postgres is already the durable store and the jobs table gives us periodic cleanup.

**Alternatives rejected:**
- *Keep Redis as an option:* two backends to test for no user; the operator chose removal.
- *Per-request store/session:* the store is created once at startup, so it owns its transactions instead.
- *Copy existing Redis state over:* no real users or tenants.

## 2026-12-25 — Schedules and retention run as periodic jobs in the one worker (E5-T3B)

**What:** `schedule_tick` (30 s) and `retention_purge` (daily, dedupe key `periodic:retention_purge:<UTC date>`)
are entries in `PERIODIC_JOBS` handled by the registry-based `apex.worker`. `schedule_worker.py`, the
Redis key `apex:retention:last_run` and the separate worker containers are gone: compose has one
`apex-worker` with a heartbeat healthcheck (also in the external-db compose). `ScheduleService.fire` now
passes `principal=f"schedule:{schedule.id}"` (it passed `user_id`, a `TypeError` on every run). The
`ChatService` wiring moved from `routes/chat.py` into `services/chat_wiring.build_chat_service`, used by the
API and the schedule job; the worker loads the embedding model once, lazily, and no longer sets
`load_dotenv(override=True)`.

**Why:** one process and one durable queue; same chat wiring avoids drift (guardrail-less, state-less
scheduled runs aside); the schedule bug was a real defect.

**Alternatives rejected:** keeping a separate schedule container (second embedding model copy, no health
signal); Redis idempotency key for retention (extra state outside Postgres); duplicating the ChatService
wiring in the worker.

## 2026-12-25 · Evaluation runs and webhook deliveries move to the job table (E5-T3)

**What:** Job types `evaluation_run` (`{run_id}`, `max_attempts=3`, crash recovery only), `webhook_delivery` (`{delivery_id}`) and periodic `webhook_retry_sweep` (30 s, below the 60 s first backoff) with handlers in `apex/jobs/handlers.py`. Routes enqueue via `JobRepository.enqueue` in the run's own transaction (the suite route no longer commits first and enqueues after) and the "Redis unavailable" 503 is gone for run creation. `WebhookService` takes an injected `enqueue` (inline delivery stays when `None`); the delivery row and its job share the request transaction. A re-claimed evaluation job (attempt > 1) resets a `running` run to `pending` before `process_evaluation_job` (which still marks failures `failed`, so the job succeeds and failed runs are not retried). Deleted `queue.py` and `webhook_worker.py` (and its compose service); `apex.worker` now runs the job worker plus the daily retention check. E2 evaluation contract test asserts the queued `jobs` row and runs it through the registry.

**Why:** At-most-once Redis lists lost jobs on crash and on commit-then-enqueue races; the table gives atomic enqueue and lease-based recovery.

**Alternatives rejected:** retrying failed evaluation runs through the job (would re-bill judge calls); keeping a Redis enqueue path for webhooks (two queues).

## 2026-12-25 · Single job worker with a handler registry (E5-T2)

**What:** New `apex/jobs/` package: `JobContext` (session factory, settings, attempt, `runtime_factory`, `extend_lease()`), `build_handlers(**handlers)` returning a plain `dict[str, Handler]` from injected dependencies, a `PERIODIC_JOBS` table of `(job_type, interval)` enqueued idempotently by the worker (pure `due_periodic_types`, plus a `periodic:<type>` dedupe key against concurrent workers), and the loop in `jobs/worker.py` (release expired leases → enqueue periodic → claim → run → `complete`/`fail`). Shutdown uses an `asyncio.Event` set from `loop.add_signal_handler`; no `load_dotenv`. A heartbeat file `/tmp/apex-worker-heartbeat` is touched every loop; compose healthcheck (T3B) should check its age, e.g. `test $(( $(date +%s) - $(stat -c %Y /tmp/apex-worker-heartbeat) )) -lt 60`. `JobRepository` gained `extend_lease` and `last_created_at`.

**Why:** One process for all job types, failures retried/dead-lettered through the DB, no module-level shutdown flag or `.env` overriding container env.

**Alternatives rejected:** module-global handler registry (hidden state, hard to test); an HTTP health endpoint (extra port for a non-HTTP process); relying only on the dedupe key for periodic jobs (it only covers active jobs, so a fast job would re-enqueue every loop).

## 2026-12-25 · Postgres job table and `JobRepository` (E5-T1)

**What:** New `jobs` table (migration `a5e1b0c7d001`, index on `(status, run_after)`, partial unique index on `(type, dedupe_key)` for queued/running jobs) and `JobRepository` (`enqueue`, `claim` with `FOR UPDATE SKIP LOCKED`, `complete`, `fail`, `release_expired_leases`). Retry/dead decision, exponential backoff (30 s doubling, cap 1 h) and lease-expiry predicate are pure functions in `services/job_policy.py`. `enqueue` only flushes in the caller's session, so the job commits with the work's data; `enqueue(dedupe_key=...)` uses `ON CONFLICT DO NOTHING` and returns the existing active job. An expired lease counts as a failed attempt (so crash loops end `dead`).

**Why:** Redis `BLPOP` queues lose work on a crash and enqueue outside the DB transaction; a durable table fixes both (E5).

**Alternatives rejected:** Redis streams (second durable store, no transactional enqueue); `SELECT` then `UPDATE` without row locking (double claims); a lease expiry that does not consume an attempt (poison jobs would loop forever).

## 2026-12-25 · Usage over all model calls, provider timeout, runtime LLM logging, one provider policy module (E3-T10)

**What:** (1) `ModelClient` has `usage()`: the sum of its `complete` calls. `ChatService` folds it into `RunResult.usage`, so the response `usage`, the `ChatEvent` and `quota_service.record` cover the agent loop plus the RAG generation, guardrail and PII calls (all use the request's one client; no global state). (2) New setting `PROVIDER_REQUEST_TIMEOUT_SECONDS` (default 60) is passed as `timeout=` to every provider model, so a hung connection fails fast and the runtime retry can act. (3) `_Caller` in `langgraph_adapter.py` calls `interceptors/llm_logging` (request/response previews, errors) on every model call; active when the logger `apex.services.chat_service.llm` is enabled for DEBUG (`LOG_LEVEL=DEBUG`), never logs keys. (4) `services/model_factory.py` moved to `runtime/providers.py` (allowed/keyless/test-only providers, `resolve_api_key`); services and `runtime/guard.py` import from it. (5) Docs: fixed T5/T9 dates and format, marked T4B superseded; `AGENT_RUNTIME=conduit` upgrade note in README and `.env.example`.

**Why:** Quota and usage must equal the sum over all model calls of a request (operator decision 2026-12-25); the SDK default timeout (~600 s) exceeded the 300 s run deadline; runtime-level logging was lost when the adapter moved; the runtime must not import upward from services.

**Alternatives rejected:** A usage accumulator argument threaded through every service (more signatures, the client already is request-scoped); a `usage` global/contextvar (hidden state); a re-export shim at `services/model_factory.py` (keeps the wrong dependency direction alive); a separate logging switch setting (the log level already is one).

## 2026-12-25 · E3-T9: remove stale Conduit guidance from docs
**What:** phase-3 README conventions now point at `AgentRuntime` and the `apex/`+`portal/` hook scope; older plan docs keep their content with a "Historical:" line; the E3-T5 entry says the CI `conduit-tests` cleanup is done (01bad06); `test_runtime_contract_both.py` renamed `test_runtime_contract.py` without the one-value parametrize. **Why:** agents follow those conventions; stale ones mislead. **Rejected:** rewriting historical plans (loses history).

## 2026-12-25 · Default to LangGraph, delete Conduit (E3-T5)

**What:** `AGENT_RUNTIME` now accepts only `langgraph` (default). Removed `runtime/conduit_adapter.py` (and with it `ScriptedModel`/`MockModel`/`create_conduit_model`; the `mock` provider is `ScriptedChatModel` in `runtime/langchain_models.py`), the `conduit-py` path dependency (`apex/pyproject.toml`, `poetry.lock` regenerated: also drops `structlog`, only needed by Conduit), `COPY conduit /conduit` in `apex/Dockerfile` (the image builds from the repo root without that directory), `PYTHONPATH=/conduit/src` and the `./conduit:/conduit` volumes in both compose files, the `conduit/` directory, and the Conduit mentions in CLAUDE.md, README, CONTRIBUTING, apex/README, docs/{README,architecture,PROJECT_STATE}.md, ROADMAP and `hooks/commit-msg`. Unit tests that parametrised over both runtimes now cover LangGraph only. Dependabot's `black` alerts in `conduit/pyproject.toml` disappear with the directory. The CI `conduit-tests` job and the `conduit/pyproject.toml` cache-key input were removed in commit 01bad06, and `conduit-tests` is out of branch protection and the Factory pipeline.

**Why:** The LangGraph runtime passes the same contract tests as the Conduit adapter (E3-T4B/T8); keeping a second implementation only doubles maintenance, keeps a vendored library and its dependency alerts alive, and complicates the Docker build.

**Alternatives rejected:** *Keep `AGENT_RUNTIME=conduit` as a fallback for a release* — the old path counted usage of the last call only and had no retry/timeout in production wiring, so a fallback would reintroduce known bugs; git history keeps it. *Rewrite historical plan docs (`docs/planning/phases`, `archive`, `ATTACHMENTS_PLAN.md`)* — they describe past work; left unchanged.

## 2026-12-25 · LangGraph runtime parity and cleanup (E3-T8)

**What:** (1) SDK errors of the added providers (openai/anthropic/groq `APIConnectionError`, `APITimeoutError`; 429/5xx via `status_code`) map to retryable `ProviderError` with `status_code`/`retry_after` in `langgraph_adapter`; the Conduit adapter now maps `ConduitTimeoutError` to a retryable `ProviderError` too, so a provider timeout is the same error type on both runtimes and only the run deadline raises `RuntimeTimeout`. (2) One `model_factory.resolve_api_key` replaces `ChatService._resolve_api_key` and `judge._resolve_judge_api_key`; the judge now fails early with "ENV not set" instead of passing `None` on (and no longer falls back to `OPENAI_API_KEY` for unknown providers). (3) Tests: SDK errors, non-deadline timeout, retry cut short by the deadline, guard rejection of `mock` on the LangGraph runtime, shared mock script; `test_chat_service_usage.py` rewritten on Apex types with a fake runtime. (4) Dates of E2-T9/E3-T3/T3B/T4/T4B entries corrected to commit dates; E3-T7 entry added below. Per-runtime mock-script sharing and `validate_model_spec` in `client()`/`run()` were already done in T4B.

**Why:** Contract tests must pass on both runtimes; a connect timeout must be retried as under Conduit; two copies of key logic drift.

**Rejected:** Importing SDK error classes lazily by name (fragile); keeping the judge's lenient `None` key (hid config errors until the provider call).

## 2026-12-25 · Runtime contract hardening: deadline, retry cap, shared ModelSpec guard, ProviderError fields (E3-T7)

**What:** `settings.agent_deadline_seconds` (env `AGENT_DEADLINE_SECONDS`, default 300) is passed as `RunRequest.deadline`; the whole run is bounded by `asyncio.timeout` and raises `RuntimeTimeout` only when that deadline expires. Retries are bounded by `RetryPolicy.max_attempts` and are skipped when the backoff would exceed the remaining deadline. `runtime/guard.py::validate_model_spec` is the shared `ModelSpec` guard (provider required; `mock` only when the spec's environment is `test`) that every adapter calls before building a model. `ProviderError` gained `status_code` and `retry_after` (from `Retry-After`) next to `retryable`. Commit b7f0f83.

**Why:** Conduit had no deadline and no retry; the guard must not depend on which adapter runs.

**Rejected:** Per-adapter guards (drift); a per-call timeout only (does not bound retries plus tool loop).

## 2026-12-25 · LangGraph provider models, AGENT_RUNTIME selector, scripted fake (E3-T4B) — superseded by E3-T5

> **Superseded by E3-T5:** `AGENT_RUNTIME=conduit|langgraph` (default `conduit`) and the two-runtime suite no longer exist; only `langgraph` remains and the suite covers it alone. Kept for history.

**What:** `runtime/langchain_models.py::build_chat_model(ModelSpec)` builds `langchain-openai` (openai, openai_compatible/ollama with keyless placeholder key and default `http://localhost:11434/v1`, Azure with `api_version` default `2024-02-01`), `langchain-anthropic` and `langchain-groq` chat models (SDK retries off: the runtime owns retry/deadline). Test-only `mock` provider = `ScriptedChatModel`, replaying `config["replies"]` one per call, cycling, text or `{"tool_call": ...}`, `Usage(10, 5, 15)` per call; `LangGraphRuntime` shares one scripted model per script per runtime, as the Conduit adapter does, so the KB tool's nested call consumes the same script. `AGENT_RUNTIME=conduit|langgraph` (default `conduit`) is read by `runtime.factory.build_runtime`; `get_agent_runtime` is the FastAPI dependency injected into `get_chat_service` and the evaluation routes, and workers call `build_runtime()`. Guardrail/PII/RAG tools get their model client from the injected runtime via `ChatService`. A two-runtime unit contract suite (plain, tool call, usage sum, max iterations) checks the swap without Postgres.

**Why:** The swap must be checkable per runtime before Conduit is removed (T5); a fresh runtime per request avoids global state.

**Rejected:** A module-level runtime singleton (hidden global, shared mock scripts across requests); a `mock` provider in the real provider builders (would leak test doubles outside `environment == "test"`).

## 2026-12-25 · LangGraph runtime adapter: graph, tool loop, usage, retry (E3-T4)

**What:** `runtime/langgraph_adapter.py::LangGraphRuntime` implements `AgentRuntime` with a LangGraph `StateGraph` (model node -> tools node -> loop) over `langchain-core` chat models (`langgraph` 1.3.6 and `langchain-core` 1.9.6 added to `apex/pyproject.toml`). The cap is `max_iterations` model calls, then `MaxIterationsExceeded` (same as Conduit's loop). Usage is read from `AIMessage.usage_metadata` of every model call, including `input_token_details.cache_read/cache_creation`, and summed with `Usage.aggregate`. Tool failures are returned to the model as a tool message (`Error executing tool: ...`, `Error: Tool 'x' not found`), as the Conduit loop does. Retry (429, 5xx, timeouts; backoff, `Retry-After`, bounded by the remaining deadline) and the total deadline (`asyncio.timeout` -> `RuntimeTimeout`) match the Conduit adapter. `RetryPolicy`/`backoff_delay` moved to `runtime/retry.py` so both adapters share them. The chat model factory is injected; provider models and the runtime switch come in T4B.

**Why:** Contract tests must pass on both runtimes before Conduit is deleted; sharing the retry code keeps semantics identical.

**Alternatives rejected:** `langgraph.prebuilt.ToolNode`/`create_react_agent` (tool errors and the iteration cap have different semantics than the contract; custom nodes are ~30 lines); duplicating the retry policy in the new adapter.

## 2026-12-25 · Apex-owned RAG types, stores and tool specs (E3-T3B)

**What:** New `apex/rag/` package: `Document` (dataclass, non-empty content + str metadata), `split_text`/`split_document` (port of Conduit's `RecursiveSplitter`, defaults 1000/200), `Embeddable` protocol + `EmbeddingModel`, `VectorStore` protocol + `MemoryVectorStore`, `RetrievalResult`/`Retriever`/`VectorRetriever`, `format_context`/`build_prompt` (the retrieve-then-format step; `AnswerChain` does the single runtime `complete`). `storage/{vector_store,pgvector_store}.py`, `ml/rag/*`, `KnowledgeService` and `RAGToolService` use them; `PgVectorStore` constructor and table layout are unchanged. Unused `ml/rag/pipeline.py` (`RAGPipeline`, built on Conduit's `RAGChain`) is deleted. RAG tools, the merged `search_knowledge_bases` tool and API tools are now runtime `ToolSpec`s built by `runtime/tools.py::make_tool_spec` (validates the arguments dict against a pydantic model, wraps failures in the new `runtime.ToolError`, same messages as before); `create_conduit_tool*` became `create_tool_spec*` and `tool_spec_from_conduit` is gone. Golden tests (`tests/unit/rag/test_splitter_golden.py`, fixture generated from Conduit's splitter before removal; 40 text/size cases) pin chunk output byte-for-byte.

**Why:** Conduit can only be deleted once nothing but the adapter imports it; ingestion must not change, so chunking is pinned by fixtures rather than by reasoning.

**Alternatives rejected:** keeping pydantic `Document` (no validation need beyond non-empty content; dataclass matches the task); porting the other splitters (unused by Apex); an adapter shim around Conduit's splitter (keeps the dependency).

## 2026-12-25 · Single-call LLM uses go through the runtime (E3-T3)

**What:** The judge (`create_judge_model` now returns a `ModelSpec`; `run_judge(..., client=|runtime=)`), `EvaluationService` (one `runtime.client(spec)` shared by the concurrent judge calls), `GuardrailService.check_input(client=)`, `PiiDetector.scan/scan_llm(client=)`, `QueryParser(client)` and the RAG tool's generation (`ml/rag/answer_chain.py::AnswerChain`, replacing Conduit's `RAGChain`; still exactly one `client.complete` per tool call) all use `ModelClient.complete`. `ChatService.chat` opens one scoped client per request (AsyncExitStack) and hands it to guardrails, PII scan and RAG tools; the three `# type: ignore[attr-defined]` on `async with <model>` are gone. `create_conduit_model`, `ScriptedModel`, `create_scripted_model` moved into `runtime/conduit_adapter.py`; `services/model_factory.py` keeps only `ensure_provider_allowed`/`is_keyless_provider`. `interceptors/llm_logging.py` is now runtime-level (`log_llm_request/response/error` on `ChatMessage`, same logger `apex.services.chat_service.llm`, DEBUG level, 500-char preview) called from the adapter's metered model, so `complete` calls are logged too. `runtime/factory.py::build_runtime` is the one place choosing the default runtime.

**Why:** Every model call must be reachable through `AgentRuntime` so the LangGraph adapter can replace Conduit. The `mock` script must still advance one reply per call across the agent loop and the RAG tool's client, so `ConduitRuntime` caches scripted models per runtime instance (the runtime is per `ChatService`, i.e. per request) instead of per `open`.

**Alternatives rejected:** subclassing `RAGChain` (keeps the Conduit model type); passing the runtime into each service and opening a client per call (a fresh `mock` script per call breaks the chat contract test's three-reply script); a process-wide scripted-model cache (hidden global state).

## 2026-12-25 · Conduit adapter behind AgentRuntime; ChatService uses the runtime (E3-T2)

**What:** `apex/runtime/conduit_adapter.py` (`ConduitRuntime`) implements `AgentRuntime` over `conduit.agent.loop.tool_loop`. A `_MeteredModel` wrapper around the model records usage of every model call and retries retryable failures (429, 5xx, Conduit timeouts) with bounded exponential backoff (3 attempts, 0.5 s start, 8 s cap, jitter, `Retry-After` honoured). `run` is bounded by an overall deadline (`RunRequest.deadline`, default 300 s) and raises `RuntimeTimeout`. Errors map: `MaxIterationsError` -> `MaxIterationsExceeded`, timeout -> `RuntimeTimeout`, `ProviderError`/`RateLimitError` -> `ProviderError(retryable=...)`. `ChatService` dropped `make_agent`, `_stored_messages_to_conduit`, `_conduit_message_to_stored`, `_build_user_content` and Conduit message/usage types; it builds a `RunRequest` from Apex types and still raises `ValueError("Agent execution failed: ...")`, so route status codes are unchanged. Conduit `Tool`s (from the RAG/API tool services) are bridged with `tool_spec_from_conduit` until T3. Without an injected runtime, `ChatService` builds a `ConduitRuntime` sharing the model instance it already hands to guardrails/RAG tools, so the `mock` script keeps one reply per call and the RAG tool's inner call count is untouched.

**Behaviour change:** the `usage` in chat responses, `ChatEvent` token columns and quota accounting are now the **sum over all model calls** of the request (tool-loop iterations included), previously the last call only (operator decision 2026-12-25). Usage is always present (zeros if the provider reports none). The RAG tool's nested generation still uses its own model call and is not counted until T3. Stored-conversation slicing now uses the request length instead of assuming a system message was present.

**Why:** Retry/timeout/usage become part of the runtime so the LangGraph adapter has to meet the same contract; previously a single 429 or a hung provider failed the whole chat.

**Alternatives rejected:** Conduit `RetryInterceptor`/`TimeoutInterceptor` (retry ignores the overall deadline and cannot be tested without real sleeps; the usage hook would still be separate); `make_agent` + a usage interceptor (works, but `tool_loop` directly gives the exact message list and keeps the wrapper in one place).

## 2026-12-25 · AgentRuntime contract (E3-T1)

**What:** New `apex/runtime/` package: `ChatMessage` (multimodal blocks, tool calls, `tool_call_id`, stored-dict round-trip), `ToolSpec`, `ModelSpec`, `RunRequest`/`RunResult` (tool-call records, iterations, `Usage` summed over all calls via `Usage.aggregate`), `AgentRuntime` protocol (`run`, `complete`, scoped `client(spec)` async context manager) and `RuntimeTimeout`/`MaxIterationsExceeded`/`ProviderError(retryable)`. The `mock` provider (test env, scripted replies) is documented as part of `ModelSpec` behaviour.

**Why:** One Apex-owned interface lets Conduit and LangGraph adapters pass the same contract tests. The scoped `client` owns open/close, so the `# type: ignore[attr-defined]` on `async with <model>` become unnecessary once callers adopt it.

**Alternatives rejected:** re-exporting Conduit types (keeps the dependency); making `Usage` fields all optional (quota code would need None checks everywhere; only cache fields are optional).

## 2026-12-24 · Knowledge contract test seeds a second KB to prove isolation (E2-T9)

**What:** `test_contract_knowledge_journey.py` now also creates KB B in a second org holding a chunk with the same exact phrase as KB A's target. It asserts that searches in KB A never return B's chunk (before and after deleting a KB A document), and that after deleting KB A, a search in KB B (API and store, filtered) still returns B's chunk. The journey runs inside try/finally that deletes both KBs (and thus their vectors) even if an assertion fails midway.

**Why:** The E2-T8 test could pass with the `knowledge_base_id` filter dropped, because only one KB held data. Now, if `PgVectorStore.similarity_search_with_score` skips the `metadata @> :meta_filter` clause, B's chunk (identical text, so best cosine match) ranks first in A's search and the isolation assertions fail. If KB delete removed other KBs' vectors (e.g. delete by something broader than the doc `vector_id`s), B's post-delete search returns nothing and fails.

**Alternatives rejected:** a separate isolation test (duplicates the slow upload setup); a second KB in the same org (the cross-org case is the stricter one).

## 2026-12-25 · Contract tests for the chat journey (E2-T2)

**What:** `apex/tests/integration/contracts/test_chat_contract.py` pins the chat journey over HTTP:
response shape, usage fields, multi-turn history (via the conversation-state endpoint), one KB tool
call followed by text, and rejection of missing/invalid tokens, cross-org and unknown agents. A
`contracts/conftest.py` re-exports the API integration fixtures. A `MemoryConversationStateStore` is
injected into `app.state` because the ASGI test client does not run the app lifespan.

**Why:** E3 (runtime swap) needs a user-visible safety net. Assertions are on schema and status codes
only; rejections accept the documented set of codes (401/403 unauthenticated, 400/403/404 cross-org)
so a later move from 400 to 404 does not break the contract. History is asserted through the public
state endpoint, not internals.

**Alternatives rejected:** *Asserting exact status 400 for cross-org* (couples to the current
ValueError mapping). *Real Redis for state* (the store contract is identical and CI Redis is not
needed). *Moving fixtures to a top-level conftest* (out of scope; churns existing tests).

## 2026-12-25 · Knowledge contract test runs on pgvector (E2-T8)

**What:** `test_contract_knowledge_journey.py` builds a `PgVectorStore` explicitly (fixture `pgvector_store`), shares it between the ingestion task and the search route, and asserts the type, so it no longer depends on `VECTOR_STORE_TYPE` (CI sets `memory`). Ranking uses three text docs sharing most words with the exact phrase in one; delete asserts remaining docs still return and none match the deleted content/source/id; KB delete asserts 404s and that the store (filtered and unfiltered) holds no vectors of that KB. (Cross-KB isolation was added in E2-T9.)

**Why:** A contract test that never touches pgvector cannot protect E4 retrieval changes. As first written (E2-T8) only one KB held data, so filtered and unfiltered searches returned the same rows and a dropped `knowledge_base_id` filter went unnoticed; E2-T9 closes that (see the entry above). The test does fail if vectors are not deleted (deleted chunk still returned by search; leftovers non-empty).

**Alternatives rejected:** changing CI `VECTOR_STORE_TYPE` to `pgvector` (workflow files out of scope, would change all integration tests); optional CI diff: set `VECTOR_STORE_TYPE: pgvector` in `.github/workflows/backend.yml`.

## 2026-12-24 · Close test-double gaps from E2-T1 review (E2-T7)

**What:** `FakeEmbeddingService` now has `embedding_model` (a `FakeEmbeddingModel` with
`embed_query`/`embed_texts`), so KB-tool and merged-KB RAG work under the fakes. The embedding
factory returns an `EmbeddingServiceLike` Protocol, so the `type: ignore` is gone. The model
factory's environment guard uses `environment if environment is not None else settings.environment`
(`""` no longer falls back to the process setting). `mock` is no longer in `KEYLESS_PROVIDERS`;
`ensure_provider_allowed` / `is_keyless_provider` reject it outside `test` with
`Unsupported provider: mock` before key resolution (chat service, judge, factory).

**Why:** the fake lacked a member real callers read (AttributeError at chat time); `or` made the
guard depend on process state; `mock` failed late with an unrelated key error.

**Alternatives rejected:** a plain string `embedding_model` on the fake (retrievers call
`embed_query` on it); keeping `type: ignore` (hides the next missing member).

## 2026-12-24 · E2-T4: evaluation-journey contract test; worker job handler extracted

**What:** `tests/integration/api/test_evaluation_journey.py` pins judge config -> run over a saved
conversation -> job handler -> scores -> human review. The body of the worker loop moved verbatim
into `apex.worker.process_evaluation_job(run_id, redis, session_factory)`; the loop just calls it.

**Why:** The handler must be callable without a worker process or Redis queue. The test uses
fakeredis for conversation state/enqueue and scripts the judge reply via the test-only mock model
(the judge snapshot carries no ModelRef config, so the mock would otherwise return non-JSON).

**Alternative rejected:** driving the real `run_worker_loop` with a live Redis (slow, needs shutdown
signalling); changing the snapshot to carry ModelRef config (product change, out of scope).

## 2026-12-24 · Contract test: knowledge journey (E2-T3)

**What:** `tests/integration/api/test_contract_knowledge_journey.py` drives the HTTP API end to end: create KB, upload text (JSON) plus a generated PDF and DOCX (multipart), wait for all chunks to be `ready`, exact-phrase search returns the matching chunk first, delete a document and search no longer returns it, delete the KB (404 afterwards).

**Why:** Pins user-visible knowledge behaviour so E3/E4/E5 can change internals safely. Fixtures are generated in-test (hand-built PDF, python-docx), so no binary files are committed. It polls the document list rather than calling the finalize task, so it also covers the background task wiring.

**Alternatives rejected:** committed binary fixtures (opaque in review); calling `finalize_document_embeddings_task` directly (skips the route's task scheduling).

## 2026-12-24 · Deterministic test doubles for LLM and embeddings (E2-T1)

**What:** New `settings.environment` (default `development`) and `settings.embedding_provider`.
`create_conduit_model` accepts provider `mock` only when `environment == "test"`; replies come from
the ModelRef `config["replies"]` (text, or `{"tool_call": {name, arguments}}`), and `ChatService`
now passes `model_ref.config` through. `create_embedding_service` returns a hash-based 384-dim
`FakeEmbeddingService` for `embedding_provider="fake"`, again only in the test environment; all
four construction sites use it. Integration conftest enables both and adds `org_with_agent` and
`kb_with_docs` fixtures.

**Why:** Contract tests (E2) must run in CI without API keys or a model download, and the doubles
must be impossible to switch on in a real deployment (both raise outside `test`).

**Alternatives rejected:** monkeypatching `ChatService` / the embedding service in tests (does not
exercise the real wiring and breaks when E3 swaps the runtime); a standalone mock server over HTTP
(extra process, slower, needs a base URL on the connection).

## 2026-12-24 · Permissions and audit on knowledge endpoints (E1-T5)
**Commit:** ba75b64
**What:** Knowledge routes now use `require_permission`: `knowledge:view` for reads/search,
`knowledge:create` for KB create, `knowledge:edit` for KB update, uploads and KB tool update,
`knowledge:delete` for KB/document/bulk/tool deletes. Bulk delete writes one audit entry
(new `Action.DOCUMENT_BULK_DELETED`, payload holds the ids); KB tool update/delete reuse
`TOOL_UPDATED`/`TOOL_DELETED`.

**Why:** No knowledge endpoint enforced roles, so any member could write; bulk delete and tool
changes left no audit trail. Permission names are the ones already in `core/security.py`.

**Alternatives rejected:** one audit entry per deleted document (noisy, N writes); a
`knowledge:upload` permission (not defined by roles; uploads are edits); `require_scope`
(API-key oriented, `require_permission` covers both caller kinds).

---

## 2026-12-24 · Thin knowledge routes; logic moves to `KnowledgeService` (E1-T4)
**Commit:** e20a67f
**What:** `routes/knowledge.py` now only validates, calls one service method and maps the result.
`KnowledgeService` gained `list_knowledge_bases`, `list_documents`, `search`, `delete_documents`
(one `get_by_ids` ownership query, one vector delete, one `DocumentRepository.delete_by_ids`),
`ingest_documents` (shared by both upload endpoints: chunk, persist, commit, schedule embedding) and
KB-tool `list/update/delete` (it takes a `ToolRepository`). File handling is pure functions in
`services/uploads.py` (`sanitize_filename`, `validate_upload`, `extract_documents`). Domain errors
(`NotFoundError`, `ValidationError`, `UnsupportedMediaError`, `PayloadTooLargeError`, `ProcessingError`
in `core/exceptions.py`) are mapped to 404/400/415/413/500 by one handler (`api/error_handlers.py`)
registered in `main.py`. The upload-files 500 body is now generic (`Error processing file '<name>'.`, no `str(e)`); the cause is only logged.
Response mappers moved to `api/v1/mappers.py`. Paths, codes and shapes are unchanged.

**Why:** the route duplicated the upload flow, built `HTTPException`s by hand, issued O(n) queries on
bulk delete and leaked `str(e)` on 500.

**Alternatives rejected:** delegating KB-tool operations to `ToolService` (it is org-scoped and has
different conflict rules; the KB-scoped ownership check is simpler in the KB service); a status code
attribute on each exception (HTTP concerns would leak into core).

---

## 2026-12-24 · Shared knowledge dependencies (E1-T3)
**Commit:** 9046d48
**What:** `apex/api/providers.py` now owns `get_vector_store` / `get_embedding_service` (deleted from `chat.py`, `knowledge.py`, `evaluation.py`) plus `get_knowledge_service` and `get_owned_knowledge_base` (404 unless the KB belongs to the principal's org), exposed as `KnowledgeServiceDep` / `OwnedKnowledgeBase`. `knowledge.py` uses them everywhere and maps rows via pure `kb_to_response` / `document_row_to_response` / `tool_to_response`. KB tool update/delete no longer re-check `tool.organization_id` (the tool must belong to an already org-checked KB). The evaluation fallback embedding service now uses the configured model/batch size like chat did.
**Why:** the same org check was pasted ~11 times, the service was built by hand 6 times and the providers existed in three copies with separate global singletons.
**Alternatives rejected:** `model_validate` with aliases on the response schemas — `meta_data`→`metadata` and datetime→str would need validators on the schemas shared with other routes; plain mapper functions are simpler.

---

## 2026-12-24 · Extend KB org-isolation test (E1-T2)
**Commit:** c558e45
**What:** `test_knowledge_base_isolation` now also asserts org B gets 404 on `PUT` KB, list documents, search, JSON document upload and `upload-files` for org A's KB, and that org A's KB is unchanged and its document list is empty.
**Why:** Only get and delete were covered; the other KB-scoped endpoints each carry their own copy of the org check, which the E1 refactor will move.
**Alternatives rejected:** a separate test per endpoint — more setup (two orgs each) for no extra coverage.

---

## 2026-12-24 · Regression tests for `BaseRepository.update` keyword-argument call sites (E1-T1)
**Commit:** 9e0aa0d
**What:** `tests/unit/services/test_repository_update_calls.py` covers KB rename (`KnowledgeService.update_knowledge_base`), KB tool update (`KnowledgeService.update_tool`) and `ToolService.update_tool`: each asserts `update(id, **fields)` is called with keywords only and that a `None` result is handled (`NotFoundError` for KB rename and KB tool update, `None` returned by `ToolService.update_tool`). A grep of `apex/src` found no remaining positional `.update(id, dict)` calls.
**Why:** E0B fixed the three `TypeError` call sites but added no test, so a regression would go unnoticed.
**Alternatives rejected:** a real-DB integration test — slower and not needed to pin the call signature; the mocks' side effect has the real `update(id, **kwargs)` signature.

---

## 2026-12-24 · Fix T2/T4 unit-test clash; DECISIONS.md entries back outside the template
**Commit:** (this commit)
**What:** `FakeStore.get` in `test_evaluation_service.py` compares with `str(user_id)`, matching `ConversationStateStore.get(principal: str, ...)`. Moved three entries out of the "Entry shape" fence and added a marker comment after it.
**Why:** T4 made `EvaluationService` pass `str(uid)`; the fake still compared to a `UUID`, so lookups returned `None`. The entries had been inserted inside the template block by merges.
**Alternatives rejected:** changing the service back to pass a UUID — the real store signature takes `str`.

## 2026-12-24 · mypy to zero (`mypy src/apex --ignore-missing-imports`)
**Commit:** (this commit)
**What:** 98 → 0 errors. Real bugs fixed: `repo.update(id, dict)` calls in `tool_service`, `knowledge_service` and the knowledge tool route (the repo takes `**kwargs`, so these raised `TypeError`); `Optional` results of `update()`/`get_agent()` used unchecked (404/ValueError/fallthrough now); `AgentVersionRepository | None` used unchecked; `FineTuningExportService` annotation name undefined; `min_items` → `min_length` in knowledge schemas; `blpop` takes a list of keys. Added the `pydantic.mypy` plugin (understands `Field(None, ...)` defaults). `RoleResponse.from_orm` renamed `from_role` (shadowed pydantic's). Remaining `type: ignore`s are commented: redis sync/async union typing, `Result.rowcount`, dict→model coercion by pydantic, `async with` on `ChatModel`, multimodal `ainvoke` content.
**Why:** Make mypy enforceable in CI.
**Alternatives rejected:** loosening mypy config (`disable_error_code`) — hides the real Optional bugs; adding `__aenter__` to conduit's `ChatModel` ABC — cross-package change out of this task's scope.

## 2026-12-24 · Fix drifted unit/integration tests; 422 handler serialises ValueError ctx
**Commit:** (this commit)
**What:** Tests: `enterprise`/`community` fixtures in `tests/integration/api/conftest.py` set the underlying `apex_license_key` (a validly signed key / empty) via `monkeypatch` instead of assigning the read-only `settings.is_enterprise`; an autouse fixture disposes the engine after every API integration test (covers tests that use `AsyncSessionLocal` directly); tests read `user.current_org_id`, create a real connection+model_ref before creating agents, seed real agents for `chat_events`, use `/knowledge/knowledge-bases`; `test_evaluation_judge.py`, `test_evaluation_service.py`, `test_vector_store_multi_kb.py` follow the current judge/service/store signatures. Code: the `RequestValidationError` handler in `apex/api/main.py` now encodes errors with `jsonable_encoder(custom_encoder={Exception: str})`, so validators raising `ValueError` give 422 instead of 500.
**Why:** Tests had drifted from the code; the handler was a real bug (`json.dumps`/`JSONResponse` cannot serialise the `ValueError` in `ctx`). Unit test added for the handler.
**Alternatives rejected:** patching `Settings.is_enterprise` with a `PropertyMock` (bypasses the real license check); making `model_ref_id` optional on agent create (the model requires it, test was wrong).

## 2026-12-24 · Integration tests: function-scoped `client` + engine dispose; no reserved email TLDs
**Commit:** (this commit)
**What:** One shared function-scoped `client` fixture in `tests/integration/api/conftest.py` (the six per-file module-scoped copies are removed). It disposes the app's global SQLAlchemy engine after each test. `test_roles.py` registers `@test.com` addresses with a random suffix instead of `@test.invalid`.
**Why:** The module-scoped fixture kept the global engine's asyncpg pool alive across pytest-asyncio's per-test event loops, giving `InterfaceError: another operation is in progress`. Disposing the pool per test means no connection outlives its loop, and tests stay independent. `.invalid` is special-use and rejected by email-validator (422); `test.com`/`test.example` are accepted by pydantic's `EmailStr` (no deliverability check).
**Alternatives rejected:** session-wide loop (`asyncio_default_fixture_loop_scope=session` plus `loop_scope` on every test) — pytest-asyncio 0.24 needs per-test marks, easy to miss; `NullPool` / `get_db` override — change production code or bypass the real session path for a test-only concern.

## 2026-12-24 · Portal: add shadcn switch/alert-dialog/badge, Radix Dialog, unwrap Axios `.data`
**Commit:** (this commit)
**What:** Added `ui/switch`, `ui/alert-dialog`, `ui/badge` (Radix `react-switch`, `react-alert-dialog`, `react-dialog` added to package.json). Rewrote `ui/dialog` on Radix Dialog (same exports plus `DialogTrigger`, `DialogClose`, close button). usage/audit-logs/retention pages now unwrap `response.data` in their `queryFn`s.
**Why:** `npm run build` failed on missing components and `tsc` reported 27 errors. The usage/retention/audit pages read fields off the `AxiosResponse`, so they were also broken at runtime. The old custom Dialog returned null when closed, so a `DialogTrigger` could not live inside it; Radix gives it for free and is what shadcn ships.
**Alternatives rejected:** bolting a `DialogTrigger` onto the hand-rolled Dialog (would need to render children while closed); changing the `quotaApi`/`retentionApi`/`auditLogsApi` helpers to return `.data` (touches every caller).


## 2026-12-24 · Lint to zero under ruff's default rules; rule set not widened
**Commit:** (this commit)
**What:** `ruff check` is clean (122 → 0) with `E4,E7,E9,F`. `--fix` removed unused imports; `== True` SQL filters became `.is_(True)`; string-annotation names in models and `knowledge_service` are imported under `TYPE_CHECKING`; unused locals dropped; `_UNSET` moved below imports in `agent_service`. `main.py` and the three worker entry points get a per-file `E402` ignore, and `psycopg2` in `migrations/env.py` has `noqa: F401` (availability probe).
**Why:** `backend-lint` must pass so lint can be a required check. The E402 files call `load_dotenv()` before importing modules that read settings at import time, so reordering would change behaviour. `.is_(True)` is the SQLAlchemy-idiomatic form and keeps the explicit `IS true` semantics (bare column truthiness would be a different SQL expression style).
**Alternatives rejected:** widening to `I`, `B`, `UP` now — 1137 errors under a broad set, mostly churn (import sorting) that would bury review of real fixes; left for a separate task. Blanket `--unsafe-fixes` — it rewrites SQL comparisons and drops assignments with side effects.

## 2026-12-24 · CPU-only torch
**Commit:** see git log
**What:** `torch` is pinned to 2.7.1 from the PyTorch CPU index
(`https://download.pytorch.org/whl/cpu`, explicit Poetry source) on Linux and Windows,
and from PyPI on macOS. Same version as before; no other package changed.
**Why:** Apex only runs embeddings on CPU. The PyPI wheel on Linux pulls 14 `nvidia-*`
CUDA packages plus `triton` (~4 GB), which would not fit the factory's 10 GB worker
box with the rest of the toolchain, and bloats the Docker image and the CI cache.
**Alternatives rejected:**
- *CPU index on every platform:* it has no macOS wheel for `2.7.1+cpu`, so native
  installs on a Mac would fail; macOS wheels on PyPI have no CUDA anyway.
- *Skip the backend install in worker boxes:* workers could then not run backend tests.
- *Wait for E4 to remove in-process embeddings:* blocks the factory until then.

---

## 2026-12-24 · Stop ignoring portal/src/lib
**Commit:** follow-up to initial import
**What:** Anchor the Python-template rules `lib/` and `lib64/` in `.gitignore` to the repo
root (`/lib/`, `/lib64/`) and commit all of `portal/src/lib/` (API clients, auth store,
hooks, types), including 11 files that had never been committed.
**Why:** The unanchored `lib/` matched `portal/src/lib/`. Older files there were tracked
only because they predated the rule; newer ones were silently ignored, so a clean clone
could not build the portal. Found when the first public CI build failed with
`Can't resolve '@/lib/api/auth'`.
**Alternatives rejected:** *Force-add the files and keep the rule* — the next new file in
`portal/src/lib/` would be ignored again.

---

## 2026-12-24 · Fresh public repository, CI that runs, rebuild plan
**Commit:** initial import
**What:** Apex moves to a new public repository with a single import commit; the earlier
history is kept in a private archive. Backend CI runs on push and pull request with
separate `lint`, `typecheck`, `unit`, `migrations`, `integration` and `conduit` jobs;
frontend CI runs `lint`, `type-check` and `build`; gitleaks, CodeQL and Dependabot are
added. `ruff` (0.17.8) and `mypy` (2.5.0) are pinned in apex dev dependencies with an
explicit ruff rule set. Two repository fixes carried over from uncommitted work:
`AgentVersionRepository.next_version_number` locks the agent row instead of the
aggregate query (Postgres rejects `FOR UPDATE` with aggregates), and
`RoleRepository.assign` builds the `RoleAssignment` directly. The rebuild plan lives in
`docs/planning/rebuild/`.
**Why:** The old backend workflow only ran on pull requests and the repo never had one,
so lint, types and tests had never run in CI; ruff and mypy were not even installed.
Measured locally, most checks fail. A public repository gives free CI minutes, and a
fresh history keeps internal business documents out of the public record.
**Alternatives rejected:**
- *Rewrite history with `git filter-repo` and flip the old repo public:* keeps 145
  commits but rewrites every hash, and a missed path would be public permanently.
- *Path-filtered workflows:* a required check skipped by a path filter never reports,
  so pull requests wait forever.
- *`gitleaks-action`:* requires a paid license on organization accounts; the CLI is free.
- *Require every check now:* most are red; only passing checks are required, and each
  becomes required as `docs/planning/rebuild/E0B_CI_BASELINE.md` fixes it.

---

## 2026-06-25 · Phase 3.7 — Agent versioning & rollback
**Commit:** TBD
**What:** `AgentVersion` model (`agent_versions` table, JSONB `config`, per-agent `version_number`, unique `(agent_id, version_number)`). `AgentVersionRepository` (`next_version_number` row-locked MAX+1, `create_version`, `list_for_agent` desc, `get_version`). `_snapshot_config` captures `system_message`, `model_ref_id`, `tool_ids`, `knowledge_base_ids`, `guardrail_config`, `pii_config`, `max_iterations`, `temperature`, `max_tokens`, `config` as a self-contained dict (UUIDs serialised to str). `_record_version` and snapshot wired into `update_agent` (pre-edit) and `create_agent` (v1 "initial"). `restore_version`: snapshot current first (`note="before restore to vN"`), then apply target scalar fields + delete/re-add `AgentTool` rows + re-sync KB tools. Three enterprise-gated endpoints (`GET /agents/{id}/versions`, `GET .../versions/{n}`, `POST .../versions/{n}/restore`). Portal `VersionHistoryDrawer`: version list + two-version JSON diff + restore with confirm dialog + TanStack Query cache invalidation.
**Why:** Enterprise customers need an undo path for accidental agent edits; "snapshot before edit" matches the lowest-friction mental model (no explicit save required). Storing the resolved config blob (not a diff) means restore never depends on the history of schema changes in related tables (tools, model-refs) — a version stays restorable even after referenced rows are deleted.
**Alternatives rejected:**
- *Store a diff (forward/backward patch) instead of a full snapshot:* diffs are fragile when referenced rows are deleted or renamed; full-snapshot restore is a trivial field-set with no join. Storage cost is negligible (config blobs are small).
- *Use auto-increment global sequence for version_number:* per-agent monotonic numbering (MAX+1 with row lock) gives stable human-readable version numbers (`v1, v2…`) per agent; global sequences would produce large opaque numbers that skip gaps per agent.
- *Restore by replaying patches back to target version:* requires a complete, ordered history with no gaps; the snapshot approach is independent of sequence completeness.

## 2026-06-25 · Phase 3.6 — Conversation retention policies
**Commit:** TBD
**What:** `RetentionPolicy` model + `retention_policies` table (UNIQUE per org, CASCADE FK, `enabled=False` default). `RetentionPolicyRepository` (`get_by_org`, `list_enabled`, `upsert`). Batched `delete_older_than` (IN-subquery + LIMIT loop) added to `ChatEventRepository`, `SavedConversationRepository`, and `EvaluationScoreRepository` (scores join through `EvaluationRun.organization_id` — no direct org FK on scores). `retention_worker.run_once`: per-org, per-resource cutoffs; per-policy try/except so one org failure doesn't roll back others; audit row written directly via `AuditLogRepository.create` with `user_email="system:retention"` (can't use `AuditLogger` — it requires a Request). Daily tick in eval worker via `_maybe_run_retention` guarded by Redis key `apex:retention:last_run`. `GET/PUT /orgs(/{id})/retention` (enterprise-gated). `retention_audit_floor_days=30` setting guards the PUT. Portal settings page with per-resource day inputs, enable/disable toggle, and destructive-action confirm dialog.
**Why:** Enterprise compliance mandates (GDPR right-to-erasure, data minimisation, SOC 2 retention schedules) require automated, auditable data purge. Default `enabled=False` prevents accidental deletion on upgrade.
**Alternatives rejected:**
- *Dedicated `apex-retention-worker` process:* retention volume is low (one daily pass); reusing the eval worker avoids a second compose service, Redis connection, and deploy artifact. The Redis timestamp key makes it safe to add more processes later without double-purging.
- *Unbounded mass DELETE:* batched IN-subquery + LIMIT loop avoids table-level lock escalation on large backlogs.
- *`KEYS` for Redis conversation scan:* `KEYS` is O(N) and blocks the server; `SCAN` with cursor is non-blocking. The Redis 1d TTL already expires most conversation-state keys — the SCAN is best-effort cleanup for any pinned/long-lived entries.
- *`AuditLogger.log` in worker:* `AuditLogger` requires a `Request` for IP/user-agent. Worker writes `AuditLogRepository.create` directly with `user_email="system:retention"` — consistent with PII pipeline's `user_email="system"` pattern.
- *Per-org transaction:* one `session.commit()` per policy (not one global commit) isolates failures; org A's DB error rolls back only org A's purge.

## 2026-06-23 · Phase 3.3 — Advanced RBAC (data-driven roles)
**Commit:** TBD
**What:** `Role` + `RoleAssignment` tables; `RoleRepository` + `RoleService.resolve_permissions`; `require_permission` dependency; roles API (`GET/POST/PATCH/DELETE /roles`, member assign/unassign); JWT permissions baked from resolved role assignments at login; built-in system roles seeded per-org on creation (`admin`, `agent_builder`, `analyst`, `end_user`); existing member backfill in migration; portal roles management page; all hardcoded `membership.role == "org_admin"` checks replaced with `require_permission`.
**Why:** Static `ROLE_PERMISSIONS` map can't model per-org custom roles or multi-role assignments needed for enterprise customers. Making roles data-driven (DB rows) while keeping the existing permission-string vocabulary (`agents:write`, `*`, etc.) and enforcement layer (`has_permission`, `require_scope`) unchanged minimises blast radius — only the *source* of permissions changes, not how they're checked.
**Alternatives rejected:** Replacing `has_permission` with a new enforcement layer — unnecessary; the existing wildcard logic is correct. Instant token revocation on role change — out of scope; permissions are JWT-snapshotted at login/refresh, so a role change takes effect on next token refresh. This is a deliberate tradeoff (simpler, no token blacklist needed) documented in the impl plan.

## 2026-06-23 · Phase 3.2 — Audit logs
**Commit:** TBD
**What:** Append-only `audit_logs` table + `AuditLogger` service wired into all mutating routes. `GET /audit-logs` (enterprise-only, org-admin). Portal viewer with filters + expandable payload diff.
**Why:** SOC 2 compliance prerequisite. Audit trail must record who/what/from-where/when for every mutation, survive actor deletion (`user_email` snapshot + SET NULL FK), and never block the user's action (`AuditLogger.log` swallows its own exceptions). Designed as append-only — no UPDATE, no soft-delete — so the table can never be silently tampered with via the app layer.
**Alternatives rejected:** Middleware-level audit capture — rejected because it requires reverse-engineering the response to determine success/failure and can't cheaply extract before/after state. Write-after-commit (vs write-after-success-before-return) — rejected because we lose the row if the commit rolls back elsewhere; write-before-return with its own flush keeps it in the same transaction window without blocking the caller on a separate async task.

## 2026-06-22 · SSO refactor — School B strict separation
**Commit:** TBD
**What:** Moved SAML implementation out of the community repo. Created `sso_registry.py` (Protocol + relay-state helpers) as the community-side seam. Community SAML routes (`/saml/{slug}/login|acs|metadata`) now delegate to a registered `SsoHandler`; return 404 if none is registered. Removed `sso_service.py`, `SsoCard.tsx`, `settings/sso/page.tsx`, `lib/api/sso.ts`, `test_sso_service.py`, and the `python3-saml`/`xmlsec1` deps from the community tree.
**Why:** Strategy doc explicitly chose School B (strict separation): enterprise code is never committed to the public repo. The original implementation put the full SAML service and portal UI in the community tree — a School A pattern. The seam means enterprise can register `SsoHandler` at startup and community routes work transparently; a community-only build returns 404 on all SAML endpoints.
**Alternatives rejected:**
- *Keep SSO config CRUD routes in enterprise too (full route registry):* would require a general-purpose FastAPI `include_router` registry, adding complexity. The CRUD routes (`GET/PUT /auth/sso`) contain no SAML logic — they're plain DB operations via `SsoConfigRepository` — so they stay in community behind `require_enterprise`. Only the SAML assertion processing is enterprise-specific.
- *Keep `python3-saml` in community as an optional dep:* it pulls in `xmlsec1` system packages that inflate the Docker image and have a non-trivial security surface. Enterprise installs it separately.
- *Leave relay state helpers in enterprise:* the community ACS stub must call `verify_relay_state` to reject replayed or tampered requests before delegating to the handler. Moving both to `sso_registry.py` keeps the CSRF protection in community code where it can be audited without the private repo.

---

## 2026-06-18 · Phase 2.2 — Org API keys (control-plane programmatic access)
**Commit:** TBD
**What:** `ApiKey` model + Alembic migration; `generate_api_key` helper; `ApiKeyRepository`; `get_current_principal` combined auth dependency; `require_scope` factory; `check_api_key_rate_limit`; `POST/GET/DELETE /api-keys` endpoints (JWT-only management); all 10 control-plane route files migrated from `get_current_user_from_token` to `get_current_principal`; portal `ApiKeysCard` + settings page + Sidebar nav link.
**Why:** Allows machine-to-machine access (CI/CD, scripts, internal tools) to the control plane without managing JWTs. Also exposed a pre-existing bug in `monitoring.py` (`organization_id` key instead of `org_id`) which was fixed as part of the migration.
**Alternatives rejected:**
- *bcrypt-only key hash (as in original spec):* bcrypt is ~100ms and unindexable — a per-request lookup would require a full table scan + N comparisons. Followed the Phase 1.5 `AgentPublicToken` dual-hash convention instead: `key_fast_hash = HMAC-SHA256(plaintext, secret_key)` is indexed and O(1) on the hot path; bcrypt hash is kept as defense-in-depth only.
- *Mutating `get_current_user_from_token` to also accept API keys:* would have silently changed behavior for JWT-specific routes (token refresh, `orgs` claim consumers). Introduced `get_current_principal` as a separate dependency instead — JWT-only routes explicitly keep the old dep, making the distinction visible in code.
- *Scope enforcement replacing role permissions for JWT users:* JWT callers already have expanded role permissions from the token; `require_scope` maps the scope vocabulary onto the existing `has_permission` check rather than re-implementing RBAC, keeping JWT and API key callers behaviorally consistent.

---

## 2026-06-17 · Phase 1.5 F — Public chat endpoint
**Commit:** TBD
**What:** `POST /api/v1/public/chat` in `apex/api/v1/public/chat.py`. Auth via `get_agent_session` (rate limit + origin check already wired in). `agent_id` comes from the token session, never the body. Generates a `conversation_id` server-side if none supplied, returns it in the response body alongside `session_id` so clients can continue the conversation. Echoes `X-Apex-Session` response header. `PublicChatRequest`/`PublicChatResponse` added to `schemas/public.py`; reuses `Attachment`, `ToolCallResponse`, `UsageResponse` from `schemas/chat.py`. Calls `ChatService.chat()` with `source="api"` and `token_id` for attribution.
**Why:** This is the core of Phase 1.5 — a single endpoint an external product calls to chat with a named agent using the entire existing pipeline (RAG, tools, guardrails, monitoring) without any new LLM logic. The conversation_id server-side generation is needed because external clients have no prior state to generate a meaningful ID from.
**Alternatives rejected:** Requiring the client to supply conversation_id — puts unnecessary burden on simple integrations (e.g. a chat widget) that just want to start a conversation.

---

## 2026-06-17 · Phase 1.5 E — Per-agent public token rate limit
**Commit:** TBD
**What:** `check_public_token_rate_limit` in `rate_limit.py` — fixed-window, 60s, keyed `rl:pub:agent:{id}:token:{id}`. Returns 429 + `Retry-After`/`X-RateLimit-*` headers on breach. Wired into `get_agent_session` (after origin check, before `touch_last_used`) so every public route gets it for free. Default 20 req/min via `public_chat_rate_limit_per_min` setting; per-token override from `AgentPublicToken.rate_limit_per_min`. Circular import between `rate_limit.py` and `dependencies.py` resolved by making `get_current_user_from_token` imports local inside their factory functions.
**Why:** Enforcing the limit inside `get_agent_session` (rather than as a per-route `Depends`) guarantees it applies uniformly to every public endpoint without repetition — including the manifest and any future routes.
**Alternatives rejected:** Sliding window — more accurate but adds ~3× Redis round-trips per request. Fixed window is consistent with the existing private-plane limits and sufficient for the threat model here (accidental runaway, not adversarial precision abuse).

---

## 2026-06-17 · Phase 1.5 D — Public router + manifest endpoint
**Commit:** TBD
**What:** `apex/src/apex/api/v1/public/` package with `manifest.py` (`GET /api/v1/public/agents/{agent_id}/manifest`). `PublicAgentManifest` schema exposes only `name`, `description`, `accepted_mime_types`, `attachments_enabled` — no system message, tools, guardrail config, or credentials. Public router mounted in `main.py` after all private routers.
**Why:** The manifest gives an embedding product a stable way to discover what an agent accepts (MIME types, whether attachments are on) without touching the control plane. Placing it on the public router confirms the router split is real: the dependency chain `get_agent_session → AgentPublicTokenRepository → DB` is the only auth path — a member JWT or no token at all returns 401/403.
**Alternatives rejected:** Including `description` as `welcome_message` — the Agent model has no `welcome_message` field; renaming `description` would be misleading. Exposing `description` directly is accurate and forward-compatible if a dedicated field is added later.

---

## 2026-06-13 · Phase 1.5 C — AgentSession + get_agent_session dependency
**Commit:** TBD
**What:** `AgentSession` dataclass and `get_agent_session` FastAPI dependency in `dependencies.py`. Validates `apx_pub_` bearer tokens via HMAC-SHA256 fast-hash DB lookup, enforces enabled/revoked state and origin allowlist, mints or reads `X-Apex-Session`, touches `last_used_at`, and returns an `AgentSession` with no control-plane rights. Also registers `AgentSchedule` in `models/__init__.py` (Phase 1.4 oversight).
**Why:** The dependency is the authentication boundary for the entire public runtime plane — every public route will declare it, so nothing on `/api/v1/public` can resolve without a valid per-agent token.
**Alternatives rejected:** Separate `public_security = HTTPBearer()` instance — unnecessary; the existing `security` instance works fine since the two dependencies (`get_current_user_from_token` vs `get_agent_session`) are selected at the route level, not at the bearer-extraction level.

---

## 2026-06-13 · Phase 1.5 A+B — AgentPublicToken model + principal generalization
**Commit:** TBD
**What:** (A) `AgentPublicToken` SQLAlchemy model + `AgentPublicTokenRepository` + four helpers in `security.py` (`generate_public_token`, `verify_public_token`, `hmac_sha256`, `check_origin`). Migration adds `agent_public_tokens` table and `source`/`token_id` columns to `chat_events`. (B) `ConversationStateMetadata.user_id` renamed to `principal: str`; `ConversationStateStore` and `MemoryConversationStateStore` methods now accept `principal: str` instead of `user_id: UUID`; `ChatService.chat()` replaces `user_id: UUID` with `principal: str` + `source` + `token_id`; private chat route passes `str(user_id)` unchanged.
**Why:** Foundation for Phase 1.5 — external public tokens need a per-request DB lookup and a conversation namespace that works for both member sessions and anonymous external sessions. Renaming the key from `user_id` to `principal` makes the abstraction explicit at the store layer.
**Alternatives rejected:** (1) Single bcrypt hash for per-request lookup — bcrypt at cost 12 ≈ 200 ms per request, unusable on a public chat hot path. Two-column approach (bcrypt for one-time portal verify, HMAC-SHA256 indexed for live requests) avoids that. (2) Keeping `user_id: UUID` and adding an overloaded path — would require diverging code inside `ChatService`; a single `principal: str` keeps internal and external sessions on one path with zero branching.

---

## 2026-06-13 · Phase 1.4 — Schedules portal UI
**Commit:** TBD
**What:** `SchedulesCard` component on the agent edit page (`/agents/{id}/edit`). Lists schedules with name, cron expression, trigger message, next/last run times, per-schedule enable/disable toggle, and delete. Inline create form with cron syntax hint. `schedulesApi` client added to `lib/api/agents.ts`. `Schedule`, `ScheduleCreate`, `ScheduleUpdate` types added to `lib/types/agent.ts`. Pre-existing TypeScript narrowing bug in `knowledge/page.tsx` fixed as a side-effect.
**Why:** Completes Phase 1.4 end-to-end — the backend API was already live but had no UI surface. Placed on the agent edit page (consistent with guardrails and other per-agent settings) rather than a separate nav item to keep agent configuration in one place.
**Alternatives rejected:** Separate `/agents/{id}/schedules` route — more navigation overhead for a feature that's logically part of agent configuration.

## 2026-06-13 · Phase 1.4 — Background triggers (agent schedules)
**Commit:** TBD
**What:** Full background-trigger feature: `AgentSchedule` ORM model + migration, `ScheduleRepository`, `ScheduleService` (CRUD + `fire()`), 5 REST endpoints under `/api/v1/agents/{agent_id}/schedules`, `schedule_worker.py` polling loop, and a new `apex-schedule-worker` Docker Compose service.
**Why:** Lets agents run autonomously on a cron schedule (daily digests, weekly reports) without a user HTTP request. `next_run_at` is stamped before firing so a mid-execution crash doesn't re-fire immediately — it waits for the next scheduled tick instead.
**Alternatives rejected:** `apscheduler` — adds a dependency and its own persistence layer; a 30-second async polling loop reusing the existing `AsyncSessionLocal` + `croniter` is sufficient and follows the same pattern as the eval worker.

## 2026-06-12 · Phase 1.3 health & observability — /health, /ready, JSON logging, error_type strip
**Commit:** TBD
**What:** `/health` now probes DB (`SELECT 1`) and Redis (`PING`), returning `{"status": "ok|degraded", "db": "ok|error", "redis": "ok|n/a|error"}` and HTTP 200/503. `/ready` endpoint added — returns 503 until the lifespan startup block completes (embedding model, Redis, guardrails all initialised). `utils/logging.py` gains `JsonFormatter`; production (`debug=False`) emits JSON log lines for structured log aggregators; dev keeps the human-readable text format. `global_exception_handler` now gates `error_type` behind `settings.debug` so internal class names are not leaked to production clients.
**Why:** Kubernetes/Docker healthchecks need a real liveness signal and a readiness gate; log aggregators (Datadog, CloudWatch, Loki) need structured JSON. Leaking `error_type` in 500 responses is an information-disclosure risk in production.
**Alternatives rejected:** `slowapi` for rate limiting (Gap 2) and a third-party health-check library — both add dependencies when the existing Redis client and SQLAlchemy engine are sufficient.

## 2026-06-12 · Phase 1.3 input validation — chat length, file MIME/size/filename
**Commit:** TBD
**What:** `ChatRequest.message` capped at 8000 chars (Pydantic `max_length`). File
upload endpoint: MIME allowlist (pdf/txt/md/docx → 415 on others), 50 MB size cap
checked after read (→ 413), filename sanitized via `os.path.basename` + regex
stripping non-word characters (path traversal prevention).
**Why:** No upper bound on message length meant an attacker could send arbitrarily
large payloads into the LLM call (cost drain, potential DoS). File uploads had no
MIME filter (any content type accepted) and no size cap (memory exhaustion risk).
Unsanitized filenames could carry path traversal sequences into metadata.
**Alternatives rejected:**
- *Check Content-Length header for file size*: clients can spoof it; checking
  `len(file_content)` after read is authoritative.
- *Reference `settings.max_chat_message_chars` in the Pydantic Field*: Pydantic v2
  `Field(max_length=...)` requires a literal int at class-definition time. The
  config setting documents the value; the schema enforces it.

---

## 2026-06-12 · Phase 1.3 rate limiting — Redis fixed-window per route
**Commit:** TBD
**What:** New `apex/api/rate_limit.py` with three dependency factories (`ip_rate_limit`,
`user_rate_limit`, `org_rate_limit`). Applied: login/register (10/min per IP),
chat (60/min per user), document upload (20/min per org). Returns 429 with
`Retry-After` header. Skipped gracefully when `app.state.redis` is None.
**Why:** No rate limiting meant the chat endpoint was an unlimited LLM cost drain
and auth was open to credential stuffing at any speed.
**Alternatives rejected:**
- *slowapi library*: adds a dependency and its own Redis connection. We already have
  `app.state.redis`; a thin fixed-window helper reuses it and is 60 lines vs a full
  library. The plan doc listed "slowapi or Redis-based custom" — custom wins here.
- *Middleware-level rate limiting*: would require reading the JWT in middleware to key
  by user/org, which duplicates auth logic. FastAPI `dependencies=[]` keeps the limit
  co-located with the route it guards and reuses the existing auth dependency.

---

## 2026-06-12 · Phase 1.3 auth hardening — refresh tokens + brute-force protection
**Commit:** TBD
**What:** JWT expiry reduced to 15 min. Redis-backed refresh tokens (`apx_rt_` prefix,
sha256 hash stored, 7-day TTL) issued on login/register/accept-invite/switch-org.
New `POST /auth/token/refresh` with rotation (old token deleted, new issued in one
atomic sequence). Logout accepts and revokes the refresh token. Brute-force protection
on login: Redis counter per email, 10-attempt limit, 15-min lockout, reset on success.
Graceful degradation when Redis is unavailable (tokens issued, Redis-backed features
log a warning and are skipped; dev memory-mode unaffected).
**Why:** 30-min access tokens are a large window for a stolen token. Without refresh
tokens there was no way to revoke access without changing the JWT secret. Without
brute-force tracking, login was vulnerable to credential stuffing.
**Alternatives rejected:**
- *bcrypt for refresh token hash*: refresh tokens are 32-byte random strings, not
  passwords — sha256 is safe and adds no latency per refresh call. bcrypt would cost
  ~100ms per refresh for no security gain.
- *DB table for refresh tokens*: Redis with TTL is self-cleaning and adds no migration.
  A DB table would need a cleanup job and a migration. The payload (user_id, org_id,
  role) is small and doesn't need relational queries.
- *Sliding-window rate limiter for brute force*: fixed-window (INCR + EXPIRE on first)
  is simpler, already uses the existing Redis client, and is sufficient for a 10-attempt
  threshold. A sliding window would require a sorted-set per email.

---

## 2026-06-12 · Plan Phase 1.5 — runtime exposure & agent sessions (planning only)
**Commit:** TBD
**What:** Added `docs/planning/phases/PHASE_1_5_RUNTIME_EXPOSURE.md` and synced the
strategy/roadmap/state docs: a control-plane vs. runtime-plane split (`/api/v1/public`),
a per-agent `AgentPublicToken`, a non-member agent-session principal, and a per-agent
rate/cost perimeter — so external (non-employee) users can reach an agent and one org can
run many agents, each in a different product. Refactored Phase 2 (widget/Slack/API keys)
to build on this foundation instead of inventing its own auth.
**Why:** Today every route sits behind org-member JWT on one flat `/api/v1`, so the
control plane and the runtime are indistinguishable at the network level and the only
identity is an org member. A self-hosting company that wants external users would either
mint an org account per customer (security hole) or rebuild session auth in a proxy
(re-implementing the platform). `ChatService.chat()` already authorizes by
`organization_id` and uses `user_id` only as a conversation-namespace key, so the engine
is already identity-agnostic — the missing piece is purely the edge.
**Alternatives rejected:**
- *Org-scoped public token* — would let any product reach any of the org's agents; a
  per-agent token makes the agent the product boundary and isolates cost/rate/analytics.
- *Reuse the `end_user` member role for external users* (the prior Phase 2.4 Slack plan) —
  mints org members for the public internet; replaced by the non-member agent session.
- *Renumber Phases 2–5 to insert a new Phase 2* — rejected for churn across many docs and
  PROJECT_STATE refs; used decimal **1.5** instead.
- *Fold this into Phase 2* — rejected because 2.3/2.4/2.2 each assumed their own auth; the
  foundation must exist first, so it's a prerequisite phase, not a Phase 2 sub-item.

---

## 2026-06-12 · Guardrails — provider registry architecture (Phase 1.2 enhancement)
**Commit:** TBD
**What:** Replaced the flat `InputGuardrail`/`OutputGuardrail` approach with a full provider-registry system. New package `apex/guardrails/` contains: `GuardrailProvider` Protocol, `ProviderRegistry` (singleton on `app.state`), `PatternProvider` (injection + toxicity patterns + confidence scan), `NoopProvider` (explicit skip), `LakeraProvider` (HTTP, enterprise injection/toxicity), `PerspectiveProvider` (HTTP, enterprise toxicity). `GuardrailService` (`apex/services/guardrail_service.py`) resolves providers per check, fetches credentials via `ConnectionRepository.get_guardrail_connection`, and runs checks sequentially with short-circuit. `guardrail_config` JSONB schema updated to `{checks: {injection: {enabled, provider, action}, ...}, max_input_chars, max_output_chars}`. Old flat format auto-converted by `_parse_config`. `ChatService` now accepts optional `guardrail_service` (same optional pattern as `chat_event_repo`). `ConnectionRepository` gains `get_guardrail_connection(org_id, provider)`. Portal `GuardrailConfig` type updated; `transformFormDataToApi` emits new schema with `provider` hardcoded to `pattern`/`llm`/`noop` for community.
**Why:** The flat approach hard-coded provider logic and had no extension point. The registry lets enterprise deployments plug in Lakera/Perspective via existing `Connection` records without any schema changes — just add a `connection_type="guardrail"` connection and set the env var.
**Alternatives rejected:**
- conduit Interceptor: model-scoped, not agent-scoped — would require threading agent config into a generic library.
- Per-check service methods: would proliferate surface area. Registry + protocol keeps addition of new providers to a single file.
- Credential caching: `_resolve` currently hits the DB per-request. Acceptable for now; a short-TTL cache on `(org_id, provider_name)` is the obvious next step when throughput demands it.

---

## 2026-06-12 · Fix migration branch split causing 500 on agents list
**Commit:** TBD
**What:** Rebased `add_self_querying_enabled` migration onto `add_accepted_mime_types` (was pointing to `fbe1ce11aa48`, creating a branch conflict). Also improved agents page error UX: icon + Retry button instead of bare text.
**Why:** The migration had the wrong `down_revision`, creating two Alembic heads. The DB was at `add_accepted_mime_types` so the new column was never added, causing a `UndefinedColumnError` on every `GET /api/v1/agents` call.
**Alternatives rejected:** Running `alembic upgrade heads` without fixing the chain would apply both branches independently going forward, which is fragile. Rebasing keeps a linear history.

---

## 2026-06-12 · Phase 1.1 Self-querying RAG
**Commit:** TBD
**What:** Added metadata-aware retrieval to every RAG-based agent. An optional LLM pre-step extracts structured filters from the user query (e.g. `department`, `year`) before the vector search, then applies them as JSONB containment conditions (`metadata @> ...`) in pgvector. Controlled by `self_querying_enabled` on the Agent model with a toggle in the edit UI.
**Why:** Vector similarity alone struggles when a knowledge base spans multiple departments, years, or categories. Combining semantic search with metadata pre-filtering gives substantially more precise retrieval without changing the embedding model.
**Alternatives rejected:**
- Storing filters as separate SQL columns: too rigid; metadata schema varies per KB.
- Per-key allowlist in `pgvector_store.py`: safe but brittle and limits which metadata dimensions can be filtered. Switched to JSONB containment (`@>`) with the entire filter dict as a single SQL parameter — no key interpolation, no injection risk.
- Modifying conduit's `VectorStore` abstract to carry `metadata_filters`: kept conduit's interface stable; the extra param lives in the apex `Retriever` override and `RAGChain.__call__` `pre_filters` kwarg only.

---

## 2026-06-11 · Phase 0 OSS readiness
**Commit:** TBD
**What:** Full Phase 0 implementation — secrets audit, org isolation verification,
Apache 2.0 licensing (root + conduit), enterprise license gate, GitHub Actions CI,
public docs (README rewrite, architecture/deployment/api docs, issue templates,
SECURITY.md, CONTRIBUTING.md, CODE_OF_CONDUCT.md), org isolation integration tests.
**Why:** Pre-launch checklist to make the repo safe and polished for public release.
**Alternatives rejected:**
- MIT over Apache 2.0: rejected because Apache 2.0 includes a patent grant clause
  that enterprise legal teams require.
- Full license server for enterprise gate: deferred; HMAC-signed key is sufficient
  for the first iteration and avoids a network dependency at startup.
- Org check in a base repo method: rejected because it requires a generic `org_id`
  slot on `BaseRepository` that not all models have; the current route-layer check
  pattern is explicit and auditable.

---

## 2026-06-11 · Bootstrap decision log + state KB + commit-msg enforcement
**Commit:** a82035a
**What:** Added `docs/DECISIONS.md` (this file), `docs/PROJECT_STATE.md` (the
source-of-truth status + knowledge base), a `commit-msg` git hook, and
`scripts/setup-hooks.sh`.
**Why:** Heading into the multi-phase implementation, we need durable memory so
each session knows the *why* (decision log) and the *current state* (KB) without
re-reading all the code. Status was already tracked in 5 places and had drifted
(MEMORY/CLAUDE said "monitoring is next"; it was actually done) — we needed one
authoritative status doc and a mechanism so the log never silently lapses.
**Alternatives rejected:**
- *Claude Code Stop hook as the author* — git hooks can't write reasoning, but
  the decision boundary is the commit, not the end of a chat turn. The AI authors
  the entry during the commit turn; the hook only *enforces* it exists.
- *pre-commit hook* — can't see the commit message, so it can't implement the
  `[skip-log]` escape. `commit-msg` sees both staged files and the message.
- *Yet another status file* — would have been a 6th status source. Instead
  `docs/PROJECT_STATE.md` is declared the single source of truth, the planning
  docs moved under `docs/planning/`, and the others point here.

---

## 2026-06-17 · Phase 1.5 — Control-plane token CRUD + portal UI (group G)
**Commit:** TBD
**What:** Three REST endpoints (`POST/GET/DELETE /api/v1/agents/{id}/public-tokens`)
behind org-member JWT. Portal `EmbedTokensCard` component on the agent edit page:
list tokens (prefix + status + last-used), inline create form (name, allowed origins,
rate limit), one-time plaintext reveal banner, revoke button.
**Why:** Operators need a self-serve way to issue and revoke per-agent public tokens
without touching the DB. Displaying the plaintext exactly once (then never again)
mirrors the GitHub PAT model and means the server never needs to store or re-expose
the secret.
**Alternatives rejected:**
- Separate "tokens" page: the card on the agent edit page keeps the token in context
  with the agent it belongs to, which is where operators think about deployment.
- Displaying last-4 chars of plaintext in the list: storing a suffix leaks part of
  the secret; the `token_prefix` (first 8 chars of the random body) is safe because
  it's only meaningful alongside the full token.

---

## 2026-06-17 · Phase 1.5 — Deployment docs + docker-compose annotation (group H)
**Commit:** TBD
**What:** `docs/deployment/EXTERNAL_RUNTIME.md` — responsibility split table, threat
model, nginx + Caddy reference configs, token hygiene guidelines, Cloud SaaS note.
Added inline comment to `docker-compose.yml` apex `ports:` block explaining which
path is internet-safe and pointing to the doc.
**Why:** The control-plane (`/api/v1/*`) must never be exposed to the internet.
Without an explicit note, a new operator running `docker-compose up -d` and opening
port 8000 gets both planes — a silent misconfiguration with privilege implications.
The deployment doc gives the ops team a concrete starting point rather than a blank
config to invent.
**Alternatives rejected:**
- Separate nginx compose service in the repo: too opinionated for a framework that
  ships in many environments; a reference snippet in docs is enough.
- Rate-limit as the only public-plane defence: documented that the Apex-level limit
  is an inner layer; a WAF / API gateway is expected in production.

---

## 2026-06-17 · Phase 2.1 G — Webhook REST endpoints + schemas
**What:** Added `apex/src/apex/api/v1/schemas/webhooks.py` (Pydantic schemas with
`VALID_EVENTS` set validation) and `apex/src/apex/api/v1/routes/webhooks.py` (7
endpoints: POST, GET list, GET one, PATCH, DELETE, GET deliveries, POST test).
Registered the router in `main.py` at `/api/v1/webhooks`.
**Why:** Operators need a REST surface to manage webhook registrations; the 7-endpoint
shape matches the spec (CRUD + delivery history + inline test). Org isolation is
enforced in each mutating/read endpoint by comparing `webhook.organization_id` against
the JWT `org_id` claim before acting.
**Key decisions:**
- `/test` delivers synchronously (bypasses queue) and returns `{status_code,
  response_body, latency_ms, delivered}` inline so operators get immediate feedback.
- `plaintext_secret` is returned only in `POST /webhooks` (WebhookCreateResponse);
  all subsequent reads use WebhookResponse which omits it.
- `WebhookUpdate` uses `exclude_none=True` so only supplied fields are applied.
- Event-name validation lives in `field_validator` on both `WebhookCreate` and
  `WebhookUpdate` against the shared `VALID_EVENTS` set, matching the backend spec.
**Alternatives rejected:**
- Returning secret in GET: secrets are shown once; recoverable secrets in GET would
  violate the "shown once" contract.
- Queuing the /test delivery: inline delivery gives latency measurement; queued test
  would return a delivery ID with no way to report back timing.

---

## 2026-06-17 · Phase 2.1 H — Webhook Portal UI
**What:** Added `portal/src/lib/types/webhook.ts`, `portal/src/lib/api/webhooks.ts`,
`portal/src/components/settings/WebhooksCard.tsx`, and the settings page at
`portal/src/app/(dashboard)/settings/webhooks/page.tsx`. Added "Webhooks" nav link
to `Sidebar.tsx` pointing at `/settings/webhooks`.
**Why:** Operators need a UI surface to register webhooks, inspect delivery history,
and test endpoints without hitting the API directly.
**Key decisions:**
- `WebhooksCard` is a self-contained client component (list + form + deliveries panel)
  rather than a layout with separate sub-pages, matching the pattern used by
  `EmbedTokensCard` and the Connections page.
- Inline confirm-before-delete pattern (pending state on the row) rather than a modal,
  matching the codebase's existing approach.
- `DeliveriesPanel` uses a nested `useQuery` keyed by `webhookId` so it only fetches
  when the row is expanded — avoids loading all delivery history on page load.
- `VALID_EVENTS` duplicated in the frontend constant (not fetched from the API) so the
  checkbox list is instant and doesn't depend on a backend roundtrip.

---

## 2026-06-17 · Phase 2.1 I — Webhook tests (unit + integration)
**What:** Created `tests/unit/utils/test_security.py` (7 tests for Fernet round-trip,
HMAC signing, and secret generation), `tests/unit/services/test_webhook_service.py`
(5 tests for deliver success/4xx/3rd-failure and fire_event behaviour),
`tests/integration/api/test_webhooks.py` (8 endpoint tests: CRUD + org isolation +
test endpoint), and `tests/integration/api/test_webhook_delivery.py` (2 tests: e2e
delivery + retry poller). All 12 unit tests pass; integration tests skip cleanly when
DATABASE_URL is absent.
**Why:** Unit tests cover the core delivery state-machine without requiring a real DB
or live network, making them fast and reliable in CI. Integration tests require a real
DB (gated by DATABASE_URL) so they reflect actual SQL behaviour (JSONB containment,
CASCADE deletes, index-driven retry queries).
**Key decisions:**
- Used `unittest.mock.patch("apex.services.webhook_service.httpx.AsyncClient")` rather
  than adding `respx` (not in lockfile) — avoids a new dependency for straightforward
  mock semantics.
- Integration tests follow the existing `register_and_login` / `client` fixture
  pattern from `conftest.py` so org isolation is real (separate DB rows, not mocked).
- Retry-poller test inserts a delivery directly via the repository rather than
  triggering a real failure loop, keeping the test deterministic and fast.

## 2026-06-18 · Phase 2.3 — Web chat widget (A + B + D)
**What:** Implemented the embeddable chat widget bundle and portal embed affordance.
New files: `portal/widget/src/{index.tsx,Widget.tsx,api.ts,styles.css}`,
`portal/widget/vite.config.widget.ts`, `portal/widget/tsconfig.json`,
`portal/widget/test.html`. Extended `EmbedTokensCard.tsx` with a snippet generator
and per-token snippet template viewer.
**Why:** Allows agents to be embedded on any third-party website via a single
`<script>` tag. Reuses the Phase 1.5 public chat endpoint — no new backend.
**Key decisions:**
- **Shadow DOM isolation:** widget CSS injected into shadow root via `?inline` import;
  host page styles cannot leak in and widget styles cannot leak out.
- **React bundled in:** widget must work on arbitrary third-party pages with no
  assumptions about the host page's dependencies.
- **IIFE output:** chosen over ESM so the script tag works without `type="module"`,
  maximising compatibility. Output: 149 kB raw / 48 kB gzipped (under 60 kB target).
- **Hosting — self-host for now:** `portal/public/widget.js` served by Next.js.
  `data-api-base` is required from embedders; snippet generator defaults to
  `NEXT_PUBLIC_API_URL`. CDN lift is a deployment-only change (no widget code impact).
- **Widget analytics:** deferred per spec; existing `chat_events` filtered by
  `token_id` is sufficient for now. No new `source="widget"` value added yet.
- **`widget/` excluded from portal tsconfig:** avoids `jsx: preserve` / `noEmit`
  conflicts; widget has its own tsconfig with `jsx: react-jsx`.

## 2026-06-18 · Phase 2.3 E — Widget tests
**What:** Added Playwright test suite (`portal/tests/widget.spec.ts`, 4 tests) and
CI build smoke step. Extended the Frontend CI workflow to build the widget and assert
the gzip budget (≤60 kB) on every portal PR.
**Why:** Widget is hard to unit-test meaningfully — Shadow DOM isolation and
document.currentScript behavior are runtime concerns. Playwright with fully-mocked
routes (no backend, no dev server) gives real browser coverage cheaply.
**Key decisions:**
- Routes everything through one fake origin (`http://apex-test.invalid`) — widget.js
  and API both on same host — eliminating CORS entirely from the test harness.
- `page.goto()` (not `page.setContent()`) gives the page a real origin so
  `document.currentScript` resolves correctly inside the IIFE.
- Playwright v1.20+ auto-pierces shadow DOM with standard CSS selectors — no `>>>`
  or `pierce/` syntax needed.
- E3 (origin enforcement) tested via HTTP 403 from the mock rather than real
  `AgentPublicToken.allowed_origins` enforcement — faster, no backend, still
  exercises the widget error path end-to-end.

## 2026-06-18 · Phase 3.1 — SSO / SAML
**What:** Per-org SAML 2.0 SSO for the portal (control-plane org members, not runtime end-users).
`SsoConfig` model, `SsoConfigRepository`, `SsoService` (python3-saml SP wrapper), three
public SAML endpoints (`login`, `acs`, `metadata`), config CRUD endpoints, portal settings
page, and `/auth/sso-callback` fragment-token handler.

**Key decisions:**
- **python3-saml over pysaml2**: python3-saml is a simpler, focused SP library. pysaml2 supports
  both SP and IdP and carries more complexity than we need. python3-saml also has better docs for
  the SP-only use-case and is what Okta/OneLogin recommend for SP integrations.
- **org-member SSO vs 1.5 federated identity**: Phase 3.1 SSO is for people logging into the
  **portal** (OrganizationMember). Phase 1.5 is for external end-users of an agent at runtime
  (AgentSession, no portal account). These are completely separate principal types with separate
  code paths. Do not merge them.
- **Signed RelayState for CSRF**: reuses the existing `hmac_sha256(value, secret_key)` from
  `security.py`. No new crypto primitive introduced. TTL = 10 min. Verified on every ACS call.
- **Token delivery via URL fragment**: after ACS validates the assertion, we redirect to
  `/auth/sso-callback#{access_token}&{refresh_token}`. Fragments are never sent to servers
  (no log leakage), and they fit the existing localStorage auth model without needing cookies.
  The callback page reads the fragment, calls `/auth/me` to hydrate the user, and stores tokens.
- **assertion replay guard**: SHA-256 hash of the raw SAMLResponse POST body stored in Redis
  with TTL = `auth.get_session_expiration()` (min 60 s). If the exact response bytes arrive
  twice, the second is rejected. This is simpler than extracting the assertion ID from XML and
  is equally effective (each SAMLResponse has a unique IssueInstant + ID in practice).
- **IdP metadata caching**: `metadata_url` fetches are cached in Redis for 1 h (key:
  `saml_idp_meta:{sha256_of_url}`). Avoids an IdP round-trip per login while keeping the IdP's
  cert rotation visible within the hour.
- **force_sso**: when `SsoConfig.force_sso=True` and `enabled=True`, the password `/login`
  endpoint rejects with a 403 pointing to the SSO URL. Checked on the first active org membership
  (same ordering as the main login flow).

## 2026-06-23 · Phase 3.4 — PII detection + redaction
**What:** Per-agent PII detection and redaction applied pre-/post-LLM in `ChatService`. Regex-based
(email, phone, credit card+Luhn, SSN) + LLM-based (names, addresses) via conduit. Block or redact
actions. Audit trail of redaction counts (never raw values).

**Key decisions:**
- **Single `pii_config` JSON column over 4 explicit columns**: the impl plan preferred explicit
  columns for queryability, but a single JSON blob is consistent with `guardrail_config` (same
  pattern, same API shape) and avoids 4 columns for a rarely-queried config. PostgreSQL JSONB
  is queryable if needed later. Trade-off: you can't do `WHERE pii_input_action='block'` without
  jsonb operators; acceptable for this use-case.
- **Regex + LLM split**: regex handles email/phone/card/SSN (deterministic, O(n), no latency cost).
  Names and addresses are LLM-only because regex has unacceptable false-positive/negative rates for
  free-form NER. LLM scan is skipped entirely when `name`/`address` are not in the enabled
  categories, so regex-only configs incur zero LLM latency.
- **Luhn check for credit cards**: regex alone matches too many numeric strings. Luhn cuts false
  positives significantly (all valid card numbers pass Luhn; random numbers fail ~90% of the time).
- **Fail-open vs. fail-closed per action**: `block` action treats LLM scan failure as if PII was
  found (fail-closed: safer to refuse than to leak). `redact` action proceeds without the
  LLM-detected spans on failure (fail-open: losing name/address redaction is less harmful than
  refusing the message outright). The `llm_scan_failed` flag in `PiiResult` lets the caller
  implement this without coupling the detector to the action logic.
- **Audit via `AuditLogRepository` with `user_email="system"`**: the chat pipeline doesn't have
  a `Request` or full principal dict — only the conversation's principal string (user UUID or
  session key). Using `user_email="system"` for pipeline-originated redaction events is acceptable;
  the audit viewer shows these clearly as system actions. The alternative (passing `Request`
  through `chat_service.chat()`) would complicate the signature and break the service/route
  separation. If the raw email is available in future (e.g., by threading principal data), this
  can be upgraded without changing the schema.
- **LLM scan uses the agent's own model**: the impl plan suggests a dedicated cheap model. For now,
  the agent's configured model is used for LLM-based NER. This keeps the implementation simple and
  avoids the need for a secondary model configuration. A dedicated cheap model (haiku/flash) can
  be added as a `pii_llm_model_ref_id` field if latency/cost becomes a concern.
- **Community guardrail path untouched**: `pii_config=None` (default for existing agents) causes
  all PII checks to be skipped. The Phase 1.2 guardrail path is independent and unmodified.

## 2026-06-24 · Guardrail provider selection UI
**What:** `GET /agents/guardrail-providers` endpoint exposes which providers are live for each
check type (injection, toxicity, confidence). Portal guardrails card now has per-check provider
dropdowns and a toxicity toggle (the service already supported it; the UI didn't).

**Key decisions:**
- **Endpoint on the agents router, not a dedicated `/guardrails` router**: guardrail config lives
  on agents and the portal already imports from the agents API module. No new router/prefix needed.
- **`noop` excluded from UI**: `noop` is an internal fallback, not a user-selectable provider.
  Showing it would let users "enable" a check that silently does nothing — confusing. Filtered
  server-side in the endpoint.
- **`staleTime: Infinity` on the providers query**: the list of registered providers only changes
  on server restart (env vars determine which enterprise providers load). Caching indefinitely in
  the browser session is correct; no need to re-fetch on every page visit.
- **Single-provider graceful degradation**: when only one provider is registered for a check type
  (typical community install), the dropdown is replaced with a plain text label. No empty select
  box, no noise.

---

## Phase 3.5 — Usage quotas & cost caps (2026-06-24)

Per-org monthly token + request quotas enforced in `ChatService`, on top of Phase 1.5's
per-agent limits.

**Key decisions:**
- **Redis counters, not DB rows**: counters need atomic INCR and sub-millisecond latency on every
  chat call. Redis with a month-end TTL (`_seconds_to_month_end()`) is the right fit; the
  `OrgQuota` DB row holds only the *limits*, not the *usage*.
- **Single accounting path**: reuses `result.response.usage.total_tokens` already present in
  `ChatService` post-LLM for `chat_event_repo`. No second metering path introduced.
- **Unlimited by default**: `OrgQuota` row absent → `check()` is a no-op. Fully backward
  compatible; no migration of existing orgs required.
- **Threshold de-dup via Redis SET NX**: `quota:{org}:{yyyymm}:fired:{metric}:{pct}` key set with
  same month-end TTL. `SET NX` returns truthy only once per period per threshold, so the webhook
  fires exactly once at 80% (configurable via `alert_threshold_pct`) and once at 100%.
- **`QuotaService` disabled when Redis absent**: `get_chat_service` only constructs `QuotaService`
  when `request.app.state.redis` is set. Dev/test environments without Redis continue to work.
- **`PUT /orgs/{org_id}/quota` org-scoped, not super-admin**: the caller's `org_id` from JWT must
  match the path param. Keeps the endpoint simple without a separate super-admin tier for now.

---

## Phase 3.8 — Fine-tuning data export (2026-06-25)

**What:** `POST /api/v1/evaluation/export` streams labeled conversations (OpenAI JSONL / Anthropic /
CSV) filtered by agent, date range, and score floors. `FineTuningExportService` + `ExportRequest` /
`ExportFormat` in `fine_tuning_service.py`. `iter_scored_conversations` added to
`EvaluationScoreRepository` using SQLAlchemy async streaming cursor (`yield_per=200`).
Portal `ExportPanel` popover on the evaluation page.

**Why — streaming not buffered:** Exports can be thousands of rows. Materialising the full dataset
in a list before writing the response would spike memory. `session.stream(stmt.execution_options(
yield_per=200))` + `StreamingResponse` (chunked transfer) keeps memory flat regardless of dataset
size.

**Why — no new DB model:** Export is a read-only projection over existing `EvaluationScore` +
`EvaluationRun` + `SavedConversation` rows. A separate export table or async job model (e.g. a
queued export with a status row) adds complexity and a migration with zero benefit for the
synchronous-stream approach chosen.

**Why — judge score computed in Python, not SQL:** `EvaluationScore.scores` is a JSON dict of
named sub-scores (e.g. `{"accuracy":4,"tone":5}`). There is no scalar `judge_score` column.
Computing the mean of its numeric values in a SQL JSON aggregate is dialect-specific and brittle;
computing it in the Python streaming loop (mirroring the existing `get_low_scores_with_conversations`
pattern) is simpler and correct. `min_judge_score` is therefore a post-fetch filter, not a SQL
`WHERE`.

**Alternatives rejected:**
- *Buffered response* — would load the entire export into memory before sending.
- *Async job model (queue + status poll)* — unnecessary complexity for a synchronous stream.
- *New `ExportJob` ORM model* — no state to persist; export is fire-and-forget per request.
- *Separate `/fine-tuning/export` prefix* — `POST /evaluation/export` is the natural home since
  the data comes entirely from the evaluation pipeline; avoids a detached route namespace.

---

## 2026-12-26 · Relicense to AGPL-3.0-only; remove enterprise licence-key gate
**What:** `LICENSE` is now the GNU AGPL-3.0 text (`license = "AGPL-3.0-only"` in `apex/pyproject.toml` and `portal/package.json`). Removed `ENTERPRISE_LICENSE.md`, `require_enterprise`, `Settings.apex_license_key`/`is_enterprise`, the HMAC key and `APEX_LICENSE_KEY` (compose files, `.env.example`, docs). All formerly gated routes now depend only on their `require_feature(...)` switch and permission checks; `APEX_FEATURES` is unchanged. Portal error messages no longer mention a licence.
**Why:** Operator decision (ask_bf924c60-65c): licence = AGPL-3.0, enterprise gating = remove. The HMAC key was hard-coded in the public source, so the gate protected nothing.
**Supersedes:** the 2026-06-11 Phase 0 entry (Apache 2.0 + HMAC-signed enterprise key).
**Alternatives rejected:** keeping the gate with a real licence server (needless complexity for a free, AGPL product).

---

## 2027-01-02 · Positioning: self-hosted agents with a built-in quality loop (plan `planning/quality-loop/`)
**What:** Apex is positioned as self-hosted chat agents over your own documents with a built-in quality loop. Next work: one-command install with a local model by default, replay-based test suites with a pass/fail check, an `apex` CLI and GitHub Action over an `apex.yaml` manifest, a weak-spot fix suggester (a person ships), and data-only *packs* (HR policy assistant, IT helpdesk first). Agent versioning becomes core, not an `APEX_FEATURES` switch. Docker images are published to `ghcr.io/anqahq`.
**Why:** Operator decisions 2027-01-02 ("i like it" on the quality loop and CI for agents; "for the questions i will go with your recommendation"). Suite runs today re-judge frozen transcripts, so a prompt or knowledge change cannot move a score; replay fixes the core of both directions. The competitor comparison (Dify, Flowise, Langflow, AnythingLLM, Langfuse) showed the eval loop as the one area where Apex is ahead.
**Alternatives rejected:** a visual workflow builder ("im not gonna do this"), a hosted plugin marketplace and long integration lists (operator: "i dont want that"), code plugins in packs (security and upkeep), auto-shipping fixes without a person.

## 2027-01-03 — B1: agent versioning always on; drafts (quality-loop)
- **What:** `agent_versioning` removed from `APEX_FEATURES` (version routes always on; an old value in `.env` is logged as unknown and ignored). One migration `e7b4d0a5c329` adds `agents.draft_config`, `test_suites.run_on_change`, `evaluation_runs.target/agent_version_number`, `evaluation_scores.replayed_messages` (used by later quality-loop tasks). New `GET/PUT/DELETE /agents/{id}/draft` and `POST /agents/{id}/draft/ship`; ship and `restore_version` share `AgentService._apply_config`; ship records a "before shipping draft" version and clears the draft.
- **Why:** drafts and ship depend on versions; CI-for-agents needs them in every install.
- **Rejected:** keeping the switch and gating drafts on it (two code paths, features silently off).

## 2027-01-02 — B1 review fixes: partial drafts, ship note, KB lookup
- **What:** `PUT /agents/{id}/draft` merges the sent keys over the live `_snapshot_config`, so a draft is always a full config (a partial body no longer wipes PII/guardrail config, tools, KBs or `max_iterations` on ship). Ship records the pre-ship snapshot as "before shipping draft" and the shipped config as a second version with the user's note. The org-scoped KB lookup is `ToolRepository.get_org_knowledge_base`, used by `_sync_kb_tools` and `_validate_config` (no SQL in the service).
- **Why:** B1 review (Factory): later tasks (B4 manifest, C1 fix suggester) write partial drafts; the note must describe the shipped config.
- **Rejected:** making every snapshot field required (clients must resend what they do not change); prefixing the note onto the pre-ship snapshot (restoring it would undo the change).

## 2027-01-02 — B2: replay engine (quality-loop)
- **What:** `POST /evaluation/test-suites/{id}/run` takes `target` (`live` default, `draft`, `version:N`, or `saved` for the old re-judge). A non-`saved` run replays each saved conversation: `ReplayService` feeds its user turns through `ChatService` with a detached `AgentView` (pure `overlay_config` over the agent; the ORM agent is only read, never flushed) under principal `replay:{run}:{item}`, keeps the new transcript in `evaluation_scores.replayed_messages` and judges it on the existing path. Replay chats use `source="replay"`: non-GET API tools return a stub, no `conversation.ended` webhook, quota counted, monitoring hides them unless `include_replay=true`. Runs made by `POST /evaluation/runs` keep `target=NULL` (saved behaviour).
- **Why:** suite runs judged frozen transcripts, so a prompt or knowledge change could not move a score; replay is the base of checks, CI and the fix loop. A view instead of mutating the agent means a replay of a draft can never leak into live chats.
- **Rejected:** applying the config to the ORM agent and rolling back (one stray flush changes the live agent); a parallel "replay chat" implementation (drifts from real chat); stubbing every tool, RAG included (RAG and reads are what a knowledge change must show).

## 2027-01-02 — B4: agent manifest `apex.yaml` (quality-loop)
- **What:** `apex/src/apex/manifest/` holds the Pydantic schema (version 1, unknown keys rejected, JSON Schema in `docs/manifest.schema.json`, kept current by a test) and the pure `manifest_to_config(manifest, lookup)` (names to ids; returns the keys the manifest sets, or every unknown name). `POST /manifest/apply` (`draft`/`ship`/`create`) goes through `AgentService.put_draft`/`ship_draft`, so a manifest that omits tools, knowledge or guardrails never wipes them; it also upserts the judge config and suites by name (cases become saved conversations with user turns plus a flagged reference). `GET /agents/{id}/manifest` exports.
- **Why:** CI for agents (B5) needs one file that describes an agent and its tests, applied without touching live config.
- **Rejected:** creating missing tools (a manifest cannot hold their secrets or URLs); a second write path to the draft (the B1 merge fix would drift); a judge link on the agent (no such column; export takes the judge name as a query parameter instead).


## 2027-01-02 — B5: `apex` CLI and GitHub Action (quality-loop)
- **What:** `cli/` (`apex-cli`: httpx + typer + pyyaml) is a thin client over the API with `push`, `test`, `ship`, `export`; `actions/check/action.yml` is a composite action that installs the CLI from its own checkout (`github.action_path/../../cli`), runs push and test, and posts or updates one PR comment (marker `<!-- apex-check -->`, found with `gh api`, caller's `GITHUB_TOKEN`). `apex test` starts the checks itself, because manifest apply does not trigger run-on-change. A `cli` job (ruff, mypy, pytest) is added to `backend.yml`; the workflow keeps `contents: read`, no new secret, and the only added third-party action is `actions/setup-python` pinned to a commit SHA.
- **Why:** B5 of the plan: CI for agents from a pull request. Knowledge files are synced by file name and sha256 (stored in document metadata) so a push is idempotent.
- **Rejected:** `poetry.lock` for `cli/` (no Poetry on the build host; plain `pip install` from a setuptools `pyproject.toml` needs no lock and keeps the Action dependency-free, so `poetry check --lock` from the plan is not used); a third-party comment action (supply-chain surface for one API call); deleting remote documents that disappear from `knowledge/` (push would destroy data it did not create); failing the job when the comment cannot be posted (fork PRs get a read-only token).

## 2027-01-02 — B5 review fixes: CLI hardening, hashed install, draft for new agents
- **What:** the CLI strips and validates the API key, names only the error type for transport errors, redacts the key and truncates bodies in messages, needs https (localhost excepted), treats any non-2xx or non-JSON answer as an error, and refuses symlinks under `knowledge/` and for `apex.yaml` (a symlink could otherwise upload `/proc/self/environ`). Knowledge sync pages `GET .../documents` (new `skip`/`limit`, ordered by `created_at, id`) and deletes only documents it marked `managed_by: apex-cli`. Manifest `draft` mode on a missing agent creates it and also stores the draft (`ManifestService._write_agent`), so `apex test` has a draft to check. The Action installs from `cli/requirements.lock` (`--require-hashes`, generated by `cli/scripts/gen_lock.py` from PyPI's JSON API) into a private venv, then the CLI with `--no-deps --no-build-isolation`; it edits only PR comments of the token's own user and rewrites the comment to "error" when the check cannot run. `docs/ci.md` documents shared drafts, `concurrency:`, `pull_request_target` and public-repo exposure.
- **Why:** hand review of PR #136.
- **Rejected:** `poetry`/`pip-compile` lock (not available on the build host; the script needs only the standard library); deleting every remote document not in the folder (would destroy portal uploads); a per-PR draft (needs a schema change outside B5).

## 2027-01-02 — agent-ci hand-review fixes (gate, replay errors, permissions)
- **What:** (1) `InputBlockedError(ValidationError)` is raised only where a guardrail or PII rule blocks the user message; replay ends a transcript with "[replay stopped]" only for that, any other error (provider outage, 429, deadline) fails the item, so it gets no score. (2) The gate fails when any item lacks a score on either side and reports them as `errored_items` (also in the check response and `check.completed`), so a lost target item or an errored baseline can no longer pass. (3) Draft/version replays reuse the stored `kb-rag-*` tool row (`rag_k`, template, mode, description); the in-memory tool stays as fallback. (4) Manifest cases overwrite only conversations a manifest made (user turns only); a same-named saved chat transcript is left alone and a new conversation is created. `mode=draft` still updates judge and suites live (documented on `apply`). Export maps schema errors (duplicate/empty/over-long names) to 422. (5) Draft PUT/DELETE/ship, version restore, `/manifest/apply`, starting a check and a suite run need `agents:edit` (API-key scope `agents:write`); ship, restore and applied manifests fire `agent.updated`. (6) `PATCH test-suites` rejects explicit null for name/ids/run_on_change (422); `draft_config` and `replayed_messages` store SQL NULL (`none_as_null`, no migration).
- **Why:** hand review of feature/agent-ci at 40b92135: failing baselines passed the gate as false passes; these routes spent tokens or changed live config without a permission check.
- **Rejected:** `evaluation:create` for starting checks (no built-in role holds it, org admins would get 403); a marker column on saved conversations (needs a migration; user-turn-only messages identify manifest cases); making draft mode leave the judge untouched (extra state, the suite and judge are test config, not live agent behaviour). Not done: index on `evaluation_checks.agent_id` (migration); suite create does not validate `agent_id` or saved ids (pre-existing).

## 2027-01-02 — agent-ci fixes from the Mac end-to-end run
- **What:** (a) `apex test` resolves the judge by name (`--judge`, else `judge:` of apex.yaml) through `GET /evaluation/judge-configs` and sends `judge_config_id` with the check, so a suite that never ran can be checked; without a name the server still reuses the suite's last judge. (b) Export builds id→name maps from the rows (inverting name→id dropped a model sharing its name with an older one) and includes the org's judge when `judge` is not given and the org has exactly one. (c) `ChatResponse.conversation_id` returns the supplied id, and `POST /agents/{id}/chat` creates one when none is sent (state is then kept, so the conversation can be saved for evaluation).
- **Why:** first `apex test` failed with "No judge to reuse"; exported manifests lacked model and judge; clients could not learn the id of a conversation they started.
- **Rejected:** storing the judge on the suite (needs a migration); exporting every judge (the manifest holds one); generating an id in the service (it is also used by public, schedule and replay chats that keep no state on purpose).

## 2027-01-02 — agent-ci re-review fixes (manifest marker, scan outages, write permissions)
- **What:** (1) `made_by_manifest` also accepts the assistant turn flagged `reference: true`, so a case with a reference answer is overwritten (same conversation id) on every apply instead of duplicated. (2) A PII scan outage (`llm_scan_failed` without a hit) on input raises `ProcessingError`, not `InputBlockedError`; on output it raises `ProcessingError` in a replay (normal chat still withholds the answer), so replay never scores a scanner outage as a judged block/refusal. (3) `POST/PUT/DELETE /agents` and `POST /evaluation/runs` need `agents:edit`. (4) Errored check items carry `error`: the error of the run that lacks the score (runs record one first error, not one per item). (5) `apex test --judge` with duplicate judge names exits 2 asking for a unique name.
- **Why:** re-review of PR #138: reference cases changed suite ids on every apply; scanner outages looked like guardrail blocks; agent create/update/delete and evaluation runs were open to chat-only and read-only keys.
- **Rejected:** storing a per-item error (needs a migration; the run-level error is what the worker keeps); failing normal chat on output-scan outage (changes shipped fail-closed behaviour for end users).

---

## 2027-01-03 · Bootstrap model on first registration; `POST /connections` takes `default_model` (quality-loop A3)
**What:** `APEX_BOOTSTRAP_PROVIDER` / `_MODEL` / `_BASE_URL` / `_API_KEY` (optional). When the registering org is the first org on the server (checked under the signup advisory lock) and the provider is set, `AuthService.register` calls `ModelBootstrap`: Connection (key Fernet-encrypted through `ConnectionService`, same path as pasted keys), ModelRef, and a default judge config "Groundedness & helpfulness" (1-5 rubric). It runs in a savepoint; any failure logs a warning (key redacted, exception text only) and registration continues. The key is read once from settings (`SecretStr`), and `APEX_BOOTSTRAP_` is a hard-denied env prefix so it can never be allowlisted in `APEX_SHARED_KEY_ENV_VARS`. `POST /connections` accepts `default_model` and creates the ModelRef in the same transaction; the response gains `default_model_ref_id`.
**Why:** one-command install needs a working model without manual connection + model-ref steps; the portal needs one call for "model".
**Alternatives rejected:** an env-var connection (would expose the key through `APEX_SHARED_KEY_ENV_VARS`), failing registration on bad bootstrap config (locks the operator out), a separate `/model-refs` call from the portal (two steps, partial state on failure).

---

## 2027-01-03 · Release compose + install script (quality-loop A2)
**What:** `docker-compose.release.yml` (published `ghcr.io/anqahq/apex-*` images, no source mounts, only the portal port published, `ollama` + one-shot `ollama-pull` under profile `local`) and `scripts/install.sh` (POSIX sh; generates `SECRET_KEY`, `POSTGRES_PASSWORD`, Fernet `APEX_ENCRYPTION_KEY` with `openssl` only; writes `.env` mode 600 and never overwrites it; one question local/cloud; writes `APEX_BOOTSTRAP_*`; waits for `/health` via `compose exec` since the API port is not published). Required secrets use `${VAR:?}` in the release compose so a missing `.env` fails loudly instead of running with placeholder defaults. README Quick start is the one command; the manual path moved to `docs/deployment.md`.
**Why:** Plan `planning/quality-loop/` A2: no hand-made secrets, one command to first chat.
**Alternatives rejected:** generating the Fernet key with Python (not required on the host); publishing the API port (the portal proxies `/api/v1`); insecure defaults like the dev compose.

---

## 2027-01-02 · A1: published images and a host-independent portal
**What:** The portal calls a same-origin `/api/v1/*`; a Next route handler (`portal/src/app/api/v1/[...path]/route.ts`) forwards to `APEX_API_INTERNAL_URL` (read at runtime, default `http://apex:8000`) and streams bodies. `NEXT_PUBLIC_API_URL` still wins when set. New `release.yml` pushes `ghcr.io/anqahq/apex-api` and `apex-portal` (tags `main`, `sha-<short>`, `X.Y.Z` + `latest` on tags) with job-scoped `packages: write`, `GITHUB_TOKEN`, SHA-pinned actions.
**Why:** The API base was baked at build time, so one published portal image could not serve every host. Operator approved the permission (Q6).
**Alternatives rejected:** build-time API URL per install (needs a build per host); a runtime-rewritten `next.config` rewrite (evaluated at build time in standalone output).
## 2027-01-03 · Portal first run: 3-step wizard, home checklist (quality-loop A4)

**What:** `/setup` is now Model → Agent → Try it (inline chat); the model step shows existing/bootstrapped models or one `ConnectionForm` (`withModel`) posting `default_model` to `POST /connections`. Knowledge and team invite are optional cards, not locks. `/home` is a checklist (model, agent, first chat, first test suite) and sends an org admin without agents to `/setup`; a new org admin lands on `/setup` after register. Step completion is a pure function in `portal/src/lib/setup/progress.ts`. "First chat" is a browser-local flag (`apex_first_chat_done`), set when the wizard chat gets a reply.
**Why:** plan A4: first chat in minutes, no locked steps.
**Alternatives rejected:** server-side first-chat tracking (needs a new endpoint/column for a hint); unit tests for `progress.ts` (portal has no unit test runner, only Playwright widget tests).

## 2027-01-02 · A1 rework and A5: proxy hardening, trusted proxies, release build contexts
**What:** Release workflow: the API image builds from the repo root (`apex/Dockerfile` copies `apex/...`), `latest` comes from metadata-action `latest=auto` (only X.Y.Z tags). Portal proxy: rejects `.`/`..`/slash segments (404) and asserts the upstream path stays under `/api/v1/`, drops `expect` and headers named in `Connection`, answers 502 with a fixed body when the API is down, passes `request.signal`, rewrites internal-base redirects to relative, and defaults `APEX_API_INTERNAL_URL` to `localhost:8000` outside production. New `APEX_TRUSTED_PROXIES` (default empty): when the direct peer is trusted, `apex.core.client_ip` takes the right-most untrusted `X-Forwarded-For` hop for IP rate limits and the audit log (audit logger no longer trusts the first hop from anyone). The release compose pins its network subnet and trusts it.
**Why:** Behind the portal proxy every client shared one IP for rate limits; review found a path escape to `/docs`/`/openapi.json` and a wrong Docker context.
**Alternatives rejected:** trusting all private ranges by default (spoofable if the API is ever exposed); trusting X-Forwarded-For unconditionally (the old audit behaviour). Login lockout is keyed by email, not IP, so it needed no change.

## 2027-01-02 · Trusted proxies off by default; portal drops client address headers
**What:** `docker-compose.release.yml` no longer sets `APEX_TRUSTED_PROXIES` (`${APEX_TRUSTED_PROXIES-}`, empty = off) and no longer pins the network subnet. The portal proxy drops incoming `x-forwarded-for`, `forwarded` and `x-real-ip`. `APEX_TRUSTED_PROXIES` is validated at settings load (bad entry fails startup). While walking X-Forwarded-For a hop that is not an IP (after stripping `[v6]:port` / `v4:port`, max 64 chars) ends the walk and the peer address is used.
**Why:** Next only sets X-Forwarded-For when the client did not send one, so with the portal trusted any client could pick its own rate-limit key and forge audit IPs.
**Alternatives rejected:** trusting the portal subnet (spoofable as above); making the portal set a real client IP (later item). Known limit: behind the portal alone all browsers share one rate-limit bucket.

## 2027-01-02 · first-run feature hand review fixes
**What:** Installer writes the Ollama bootstrap URL with `/v1` (what `ChatOpenAI` needs), quotes every `.env` value (single quotes, `$` stays literal), generates secrets into variables and fails when empty, shields compose from `curl | sh` stdin, cleans up its temp file and tty echo on interrupt, validates provider/model, defaults the model per provider, refuses to guess local mode without a terminal, stops when an old Postgres volume exists without `.env`, and waits for `ollama-pull`. Release compose gets project name `apex-release`, binds the portal to `127.0.0.1` by default (`APEX_BIND`), pins `ollama/ollama:0.40.0`. Dev compose forwards `APEX_BOOTSTRAP_*`. Bootstrap failures log only the exception type; whitespace-only `default_model` is rejected.
**Why:** hand review of feature/first-run: wrong base URL broke the local model, a shared project name let a release install reuse a dev checkout's DB volume, and the open port handed the first registrant the bootstrapped key.
**Alternatives rejected:** a `.env` parser in the installer (quoting at write time is enough); keeping `str(e)` in the log with key masking (exceptions can carry other secrets).

## 2027-01-02 · first-run Mac smoke fixes (installer defaults, arm64, no-key, health)
**What:** Installer defaults move to current models (anthropic `claude-haiku-4-5`, groq `openai/gpt-oss-20b`; openai/openrouter `gpt-4o-mini` are still served). `compose pull --ignore-pull-failures`, then every image from `compose config --images` must exist locally (`docker image inspect`) or the installer names the missing one; `APEX_SKIP_PULL=1` skips pulling for locally built images. TEI has no multi-arch tag, but publishes `cpu-arm64-1.10`: the installer writes `APEX_EMBEDDINGS_TAG` from `uname -m` (and exports it for an older `.env` without it); Ollama and pgvector images are multi-arch, the release compose has no reranker. Cloud mode accepts no key (`--no-key` or Enter at the prompt): then no `APEX_BOOTSTRAP_*` is written and the wizard's Model step asks; only a key with whitespace or a quote is an error (non-interactive cloud without `--no-key` still errors, so a forgotten variable is not silent). `APEX_PROJECT` (default `apex-release`) names the compose project everywhere. The portal serves `/api/health` and `/api/health/ready` (probe the API `/health`, `/health/ready`, answer only `{"status"}` with 200/503) and the installer waits on the published port. The bootstrap judge was already created on the bootstrap model ref (so the Ollama ref in local mode); a test now pins it. Bootstrap validation failures log one fixed line. Nits: HUP trap, unquoted `.env` values read, volume check also with `--no-start` (hint says stop the old containers first), `APEX_LOCAL_MODEL` goes through the quote check, final message mentions `APEX_BIND`.
**Why:** a real Apple Silicon run hit retired model ids, a failing pull for locally built images, an x86-only embeddings tag and a key-less dead end.
**Alternatives rejected:** `platform: linux/amd64` emulation for TEI (a native arm64 tag exists); proxying all of `/health` through the portal (would expose check details on the public port).

## 2027-01-02 · release images built for amd64 and arm64
**What:** `release.yml` builds `apex-api` and `apex-portal` for `linux/amd64,linux/arm64` (`docker/setup-qemu-action` v3.7.0 pinned to its commit SHA, checked with `gh api`; no new permission or secret).
**Why:** the Mac smoke run showed Apple Silicon and ARM Linux hosts would otherwise run x86-only images emulated.
**Alternatives rejected:** native arm64 runners (different runner type, more workflow change); leaving amd64 only.

## 2027-01-02 · PR #139 rework (installer probe, pinned binfmt image, no-key)
**What:** The installer reads the published address from `docker compose port portal 3000` (wildcard binds map to `127.0.0.1`), so `APEX_BIND=<ip>` and `APEX_PORT` set only in the environment work; probes use `curl --noproxy '*'` / `wget --no-proxy`. `--non-interactive --no-key` without `APEX_INSTALL_MODE` means cloud-without-key, and `--no-key` unsets exported `APEX_BOOTSTRAP_*` so compose cannot pick them up. `release.yml` pins the QEMU step's `image` to `tonistiigi/binfmt@sha256:400a4873…1f0` (tag `qemu-v10.2.3`, digest read from the Docker Hub registry API `docker-content-digest` of that tag) instead of the floating `:latest`, which runs privileged in a job with `packages: write`. A missing or invalid `APEX_ENCRYPTION_KEY` is named in the bootstrap log line. Installer tests stub `docker` and `curl`, so they no longer depend on the host's volumes.
**Why:** hand review of #139.
**Alternatives rejected:** probing only `127.0.0.1` and the `.env` port (breaks on a specific bind IP, env-only port, proxies); keeping the floating binfmt tag.

## 2027-01-02 · permission guards on the remaining write routes
**What:** `agents:edit` (the `AgentEditor` dependency) now guards agent set-default, public token create/revoke, judge config create/update/delete, saved conversation create/delete, test suite create/update/delete, human scores and schedule create/update/delete. Test suite create/update and saved-conversation create check that `agent_id` and the saved conversation ids belong to the caller's org (404 otherwise). A replay that fails because the output scan service is down now records the tokens it used against the quota before raising, like a normal run. The portal hides create/set-default/edit on the agents list and shows a no-permission card on the agent edit page without `agents:edit`. No new permission, no migration.
**Why:** with open self-registration the trust boundary is the role inside an org; these routes only checked "logged in + same org", so an `end_user` or `analyst` could mint public tokens (anyone can chat as the agent) or change suites and judges. Suite create took any agent or saved-conversation id.
**Alternatives rejected:** a new `evaluation:edit` guard (`org_admin` holds `agents:*` but no `evaluation:*`, so it would lock admins out; runs/checks already use `agents:edit`); letting analysts write human scores (analysts hold no write permission anywhere).

## 2027-01-02 · API keys need org:manage and never outrank their creator
**What:** `POST/GET/DELETE /api-keys` require `org:manage` (JWT only, as before). At API-key auth time the key's scopes and permissions are capped by its creator's current permissions (`cap_scopes_by_creator`, creator read through `RoleService.resolve_permissions`; a super admin keeps the key as is; a key whose creator row is gone is rejected with 401, since `api_keys.user_id` is `SET NULL` on user delete and there is nothing to cap by). Legacy role table: `agent_builder` gains `tools:delete`, `content_manager` matches the built-in mapping (agent_builder's rights). Tools writes need `tools:create/edit/delete`, model ref writes `connections:manage`, webhook writes and test `org:manage`; `POST /evaluation/runs` checks `agent_id` belongs to the org. Only `*` keys (or an admin's) can write tools, model refs and webhooks, because the named scopes map to none of those permissions. Portal: tools, models and agent-create controls follow `tools:*`, `connections:manage`, `agents:edit`.
**Why:** `ApiKeyCreate.scopes` defaults to `["*"]` and any member could mint one, which bypassed every permission guard (and listed or revoked any org key). Keys minted earlier kept working after their creator lost a role.
**Alternatives rejected:** a migration to store the creator's role on the key (the creator id is already stored); dropping the `*` default (breaks existing clients; the cap makes it safe).

## 2027-01-02 · pack installer (packs D1)
**What:** `apex/packs/` (pure: zip extraction + pack loader), `PackService`, `GET /packs`, `POST /packs/{name}/install`, `POST /packs/install` (zip upload), CLI `apex pack install <folder | git-url>`. A pack is `apex.yaml` + `knowledge/<kb>/<file>` (+ `README.md`); install checks everything that can fail first (existing KB names, agent name, unresolved tool/knowledge names, default model), then creates the knowledge bases and documents through `KnowledgeService`, then applies the manifest in `create` mode; a failure after the first write removes the knowledge bases created. Zip safety: declared count/size checked before anything is written, then the streamed bytes are counted while copying; absolute paths, `..`, backslashes, drive letters, symlinks and other non-regular entries, encrypted and duplicate entries are refused; extraction goes into a temp dir that is always removed; documents are limited to the upload MIME allowlist (`.md .txt .pdf .docx .doc`), files outside `knowledge/` are never read. The routes need `agents:create` and `knowledge:create` (API key scopes `agents:write` + `knowledge:write`), the org comes from the principal. The git-URL path clones on the caller's machine and uploads a zip; the server never fetches a URL. `packs/` is copied into the image (`APEX_PACKS_DIR=/app/packs`); `/packs/install` gets the upload body limit. `pyyaml` becomes a direct dependency (already in the lock as a transitive one).
**Why:** packs are the "place to add your own" of the quality-loop plan; an upload endpoint is the riskiest surface of it.
**Alternatives rejected:** server-side git clone or URL fetch (SSRF, arbitrary code in git hooks/config); `zipfile.extractall` (no streamed size check, trusts names); per-org rate limit (`org_rate_limit` accepts JWT only, the CLI uses API keys); a partial install that keeps the knowledge bases on failure (leaves debris that blocks a retry).


## 2027-01-02 · markdown documents parse (pack install fix)
**What:** `parse_file` treats `.md`/`.markdown` and `text/markdown`, `text/x-markdown` like plain text. It accepted markdown through the upload MIME allowlist but had no branch for it, so any `.md` upload was rejected as unparseable (pack installs of `.md` knowledge failed with "Could not parse file"). Unit tests run `.md` through the parser and through `extract_documents` via the pack loader's MIME.
**Why:** the allowlist and the parser disagreed; packs are mostly markdown.
**Alternatives rejected:** mapping `.md` to `text/plain` in the pack loader only (leaves the upload route broken).

## 2027-01-02 · portal: start from a pack (packs D2)
**What:** `StartFromPack` (pack cards from `GET /packs`, install, "Import pack (.zip)") on the new-agent page and in the `/setup` wizard once a model exists. After install it polls the created knowledge bases' document status (existing `useDocuments` status values, 2 s) until none is processing, then offers "Open the agent" and "Run the test suite" (finds the suite whose `agent_id` is the new agent, `POST /evaluation/test-suites/{id}/run`, goes to the run page). Install buttons are disabled without both `agents:create` and `knowledge:create`; the run button needs `agents:edit`. API errors show a title per status (409 already installed, 413, 415, 422 unresolved names, 400 unreadable) plus the server's message. New code lives in `lib/api/packs.ts`, `lib/hooks/usePacks.ts`, `components/packs/`.
**Why:** the quality-loop plan's first-run path: a working agent with a test suite in one click.
**Alternatives rejected:** a separate `/packs` page (one more place to find it); the server waiting for embeddings before responding (ties up the request, jobs already run async).

## 2027-01-02 · packs review fixes (PKfix)
**What:** (1) `apex.yaml` is parsed with `NoAliasLoader` (`apex/packs/safe_yaml.py`; the CLI has a copy, `apex_cli/safe_yaml.py`): anchors, aliases and merge keys are refused, the file is capped at 64 KB before parsing, `RecursionError` (deep nesting) is a 422. (2) A failed install now `rollback()`s, deletes the knowledge bases it created and commits, because `ingest_documents` commits each KB and the request's own rollback cannot undo that. Preflight also refuses NUL characters and values that are not JSON types (a YAML date in a rubric) in the manifest, and an existing judge name (create mode upserts judges, so a pack would have silently overwritten an org's customised judge). (3) Install routes get an org rate limit of 20/60 s (`principal_org_rate_limit`, works for JWT and API keys, keyed by org); the total uncompressed cap of a zip drops from 100 MB to 20 MB (a pack is text; 20 MB is about 25k chunks to embed, the 100 MB cap allowed ~100k); chunking runs in `asyncio.to_thread`. (4) `archive.check_directory` reads the end-of-central-directory record (ZIP64 included) and refuses too many entries or a central directory over 256 KB before `zipfile` builds its entry list; the size cap also covers a record that understates the count. (5) `apex pack install` refuses a symlinked `knowledge/` (or `knowledge/<kb>`) instead of skipping it.
**Why:** hand review of the packs feature branch (alias/merge-key bombs took 62 s and 700 MB; orphaned KBs made every retry a 409; a 98 KB zip cost 48 MB of text to embed).
**Alternatives rejected:** `org_rate_limit` as is (JWT only, would 401 API keys, which the CLI uses); a rlimit/timeout around `yaml.safe_load` (does not stop the allocation); a unique constraint on KB/agent names (no such constraint exists; concurrent installs of the same pack can still both pass preflight, noted, no migration). Backlog: DOCX expansion inside a zip is unbounded by the zip caps (the upload route has the same gap).

## 2027-01-02 · packs review fixes, round 2 (PKfix)
**What:** `check_directory` refuses any archive with a ZIP64 end-of-central-directory locator (zipfile takes its counts from the ZIP64 record whenever a locator is present, so a small classic record could hide 400k entries); it no longer parses ZIP64 values. The CLI reads `apex.yaml` up to 2 MB (the server's apply body limit), the server keeps 64 KB for a pack's `apex.yaml`. `PackService._remove` commits after each deleted KB. Impossible dates / oversized numbers in the YAML are a 422 (CLI: clear error). `unstorable` also refuses NaN/inf and lone surrogates.
**Why:** delta review of PR #152.
**Alternatives rejected:** reading the ZIP64 record ourselves (more parsing of attacker bytes for a case packs never need).

## 2027-01-02 · fix suggester (`POST /evaluation/improvements`)
**What:** `ImprovementService` loads the live config and the chosen scores (org- and agent-scoped, 404 otherwise), asks the org's judge model (requested or first judge config) through the runtime client for a Pydantic-parsed `FixSuggestion {diagnosis, kind, instructions, missing_topics, rationale}`, and only after a clean parse writes the draft (`system_message` merged into an existing draft, never live), a "Weak spot: <theme>" suite (saved conversations of the scores, merged when the suite exists) and a check of the draft on it (plus the agent's `run_on_change` checks via `draft_saved`). `kind: knowledge` writes no draft and starts no check (draft would equal live); missing knowledge is returned as topics only. Model failure or unusable output is a 502 with a client-safe message and no write. Guard: `agents:edit`. Prompt: transcripts, judge output and human comments sit in data blocks with a random per-request boundary, clipped to 1500 chars per message, 6000 per transcript, 1000 per comment/judge output, 8000 for instructions; at most 20 scores.
**Why:** plan C1; the suggester must not be steerable by stored conversation text, must not touch live config, and must not leave half a fix behind (see the review-fixes entry below: the writes now share the request's transaction).
**Alternatives rejected:** writing invented documents for missing knowledge; a fixed end marker for data blocks (forgeable); putting the route in `evaluation.py` (kept new code in `routes/improvements.py` to ease merges).

## 2027-01-02 · portal improve flow and drafts (C2)
**What:** Weak spots gets an agent picker and, for users with `agents:edit`, a "Suggest a fix" panel per cluster (`POST /evaluation/improvements`): diagnosis, live-vs-draft instructions diff, editable draft with "Save as draft", missing topics linking to the knowledge base (kind=knowledge shows topics only, no diff), and a link to `/evaluation/checks/<check_id>`. The agent edit page has "Save as draft" and a draft banner (Test / Ship / Discard). New API code is in `lib/api/improvements.ts`; the line diff is a pure function in `lib/utils/lineDiff.ts`.
**Why:** plan C2. The suggestion needs an agent, so the weak-spots view needs an agent choice; the backend has no "list checks of an agent" route, so the banner's Test links to the evaluation page and only the suggestion panel links to a specific check.
**Alternatives rejected:** a unit-test runner for the diff helper (new dependency; the helper is pure and can be tested once a runner exists); a diff library (dependency for ~30 lines).

## 2027-01-02 · portal check page with before/after and ship (C3)
**What:** `/evaluation/checks/[checkId]` reads the existing `GET /evaluation/checks/{id}` and `GET /evaluation/test-suites/{id}`: overall before/after/change, the gate reasons, one card per conversation with both answers and scores (regressions first, then unscored items). "Ship draft" shows only with `agents:edit`, for a completed check of the `draft` target whose suite has an agent; it calls `POST /agents/{id}/draft/ship`. When the check failed, the confirm dialog lists the failed gate reasons (they name the thresholds). The ship note is `shipped draft (check:<id>)`; version history parses that note and links the version to its check.
**Why:** plan task C3; no backend change needed, the note already exists on `DraftShipRequest`.
**Alternatives rejected:** a `check_id` column on agent versions (migration for a display link); a new route for the agent of a check (the suite already carries `agent_id`).

## 2027-01-02 · improve-loop review fixes
**What:** (1) `GET /evaluation/weak-spots` read `principal["organization_id"]` (principals carry `org_id`), so it was a 500 for everyone; it now uses `OrgId` and requires `evaluation:view` or `agents:edit` via `require_any_permission` (admin, analyst, agent_builder, keys with `evaluation:read` or `agents:write`; end_user and `chat:send` keys get 403) because previews are org-wide transcripts; no other principal `["organization_id"]` reads exist. (2) Drafts: `put_draft` strips `kb-rag-*` ids from `tool_ids` (they follow `knowledge_base_ids`, so an unticked KB no longer returns on ship) and drops `config: null`; the draft snapshot accepts `name`, `description`, `self_querying_enabled`, `accepted_mime_types` and `_apply_config` applies them; the agent edit page builds its draft from the same `AgentUpdate` payload as Save and leaves out `config`; draft GET/PUT return only stored keys. (3) `create_suite`/`update_suite` take `commit=False`; the suggester writes suite, draft and check in the request transaction, which `get_db` commits once or rolls back, so a failing step leaves nothing; the route always writes an audit entry (`draft: saved|unchanged`, suite id). (4) Saved ids are de-duplicated on create too. (5) Instructions over 8000 chars with kind prompt/both are a 422 instead of a silently clipped rewrite. (6) An existing draft is the base of the suggestion (its `system_message` goes into the prompt) and the response says `based_on_draft`. The swallowed model exception is logged (type + redacted message); diagnosis and rationale are capped at 1000 chars.
**Why:** hand review of feature `improve-loop`: blocking 500, and paths that lost a colleague's draft, live config or knowledge links.
**Alternatives rejected:** a 409 unless "overwrite" (extra request flag and UI); `agents:edit` only (analysts read results); adding `evaluation:*` to the builder role (needs a migration for existing orgs); validating everything before the first commit (the suite needs the draft to exist for the check, so one transaction is simpler and exact).

## 2027-01-02 · improve-loop review fixes, round 2
**What:** `GET /weak-spots` also accepts `evaluation:read` (the built-in analyst role holds that string; JWT permissions are not scope-translated); tests run the guard against the real built-in role lists. The draft replay overlay now applies `accepted_mime_types`, `self_querying_enabled` and `name` (non-null) so a draft check tests what ship applies. `_snapshot_config` includes name, description, self-querying and attachment types, so the "before shipping draft" version restores them. The suggester re-reads the draft after the model call before writing.
**Why:** hand review of PR #150.
**Alternatives rejected:** none beyond round 1.

## 2027-01-02 · API key follow-ups (FU1)
**What:** (1) An API key is rejected with 401 unless its creator is an active user (`is_active`) with an active membership in the key's org (super admins need no membership); before, a removed member's key still passed login-only routes, and one with a leftover role assignment kept full rights. (2) A `*` key stays `*` when the creator holds `*` or everything the legacy `org_admin` set grants (`ROLE_PERMISSIONS`), instead of shrinking to named scopes; its effective permissions are then the creator's own. (3) The portal hides the API Keys sidebar link and card without `org:manage`. (4) `preflight_create` checks `unstorable()` before the agent/judge name lookups, so a NUL or lone surrogate in a name is a 422, not a database 500. (5) Docs state the rule: keys are made by an org admin and never outrank the creator; keys of removed users stop working.
**Why:** re-review of PR #149 and the packs review.
**Alternatives rejected:** a migration to revoke keys when a member is removed (the check at auth time also covers deactivation and needs no hook in every removal path).

## 2027-01-02 · SAML URLs behind the portal proxy (H3)
**What:** Confirmed: the SAML routes built the python3-saml request meta (scheme, host, port, path) from `request.url`, and the portal proxy drops `host`, so the API saw `http://apex:8000` and the Destination/ACS checks and the login request URL would not match the ACS URL registered at the IdP (derived from `PUBLIC_BASE_URL`). Now `saml_request_meta` (`services/sso_registry.py`) builds it from `PUBLIC_BASE_URL` plus the request path and query; login, ACS and metadata use it. The post-login redirect already used `PORTAL_URL`. Docs: `PUBLIC_BASE_URL` must be the origin browsers and the IdP use (the portal origin when only the portal is exposed); corrected the rate-limit note (a proxy in front of the portal does not give per-client limits; the proxy must reach the API directly).
**Why:** one configured URL is deterministic and cannot be influenced by a client; no proxy header is trusted.
**Alternatives rejected:** trusting `X-Forwarded-Host`/`Proto` from `APEX_TRUSTED_PROXIES` (more moving parts, and the portal would have to forward them); forwarding the client `Host` through the portal (client-controlled).
## 2027-01-02 · unique agent and knowledge-base names per organization (H2)
**What:** `agents` and `knowledge_bases` get `UNIQUE (organization_id, name)` (`uq_agents_org_name`, `uq_knowledge_bases_org_name`, migration `a9d6f2c7e541`). The rule is case-sensitive and on the name exactly as stored: every lookup by name (`AgentRepository.get_by_name`, `_first_by_name` in manifests, the pack's knowledge-base check) compares exactly, and the schemas do not trim, so the constraint matches what the lookups can tell apart. Neither model soft-deletes (deleting removes the row), so a plain constraint frees a name on delete; no partial index. The migration first renames duplicates (oldest by `created_at, id` keeps the name; later ones become `<name> (2)`, `(3)`, ... skipping names already in use, base cut to fit 255 chars), then adds the constraints; downgrade drops them and does not undo renames. The dedupe locks the table (`EXCLUSIVE`) so no duplicate is written before the constraint exists, numbers duplicates linearly per (org, name) with batched updates, and rewrites `agents.draft_config.name` and `agent_versions.config.name` where they equal the old name (otherwise shipping that draft or restoring that version would write the now-taken name back and 409). The violated constraint is identified by the driver's `constraint_name`, not by message text. Services wrap the writes (`AgentService.create_agent`/`update_agent`/`_apply_config` for restore and draft ship, `KnowledgeService.create_knowledge_base`/`update_knowledge_base`) in `services/name_conflicts.py`, which turns an `IntegrityError` on these two constraints into `ConflictError` (409 with the name). Pack install and manifest apply go through the same service methods, so a clash at insert time (two concurrent installs) is a 409 and the existing `_remove` cleanup deletes the knowledge bases the install had created; the install's transaction scope is unchanged.
**Why:** names are looked up by name, but nothing stopped duplicates, so concurrent pack installs could create two and later lookups picked one arbitrarily (packs review).
**Alternatives rejected:** case-insensitive unique index on `lower(name)` (lookups are exact, so it would reject names the product treats as different and needs an expression index the ORM constraint cannot declare); trimming names in the schemas (a behaviour change beyond this task); an advisory lock in pack install (widens the install's scope; the constraint is the authority); catching `IntegrityError` in the repositories (they would have to know the domain error; keeping it in the service layer follows the layer rules).

## 2027-01-02 · Portal hides write actions the role cannot use (H1)
**What:** every write control now follows the permission its API route needs: knowledge (create/edit/delete per route, incl. uploads, bulk delete, KB tools), evaluation (judge configs, suites, saved-conversation runs, human review, create run: `agents:edit`), test-agent "Save for evaluation" (`agents:edit`), new-agent page (`agents:edit`), webhooks and roles pages (`org:manage`, notice instead of a form that 403s), retention policy (read-only fieldset + notice without `org:manage`), quota editor (`org:manage` instead of a role-name check), and the sidebar filters Team, Webhooks, API Keys and Audit Logs by permission through a `permission` field on the nav items. `usePermissions.hasPermission` now mirrors `core.security.has_permission` on the JWT's expanded list: literal match or `*`. It no longer treated `x:*` as granting every `x:` action (the API expands `x:*` to create/edit/view/delete only, so `org:*` never gave `org:manage`) and no longer trusts `isSuperAdmin` (the API only honours `*` in the token). The portal gets a vitest + Testing Library setup and a `frontend-test` CI job.
**Why:** since #149/#154 the API answers 403 to these writes; the portal still offered them.
**Alternatives rejected:** disabling instead of hiding (a disabled control has no recourse for the user); checking roles by name (custom roles carry arbitrary permission sets); Playwright for the gating tests (needs a running stack).

## 2027-01-02 · SSO account linking hardening (H4)
**What:** Confirmed in code: `_provision_sso_member` looked the user up globally by the asserted email and added them to the SSO org, and the session listed all their orgs (`switch_org` takes any active membership), so an org with an IdP it controls could reach another org's existing user. Now: (1) email is normalised like the request schemas (`EmailStr`); (2) existing user with a membership in the SSO org signs in (a deactivated user/membership is refused, 403 — a variant of "login as now", so admin deactivation holds); (3) existing user without one is refused (403, generic message) and nothing is linked; (4) a pending invite (inactive user, `invite_token`, membership in this org; invites carry no expiry in this codebase) is accepted, as accept-invite does; (5) unknown email creates an SSO-only user (random password) with this org as only membership. SSO sessions are confined: the access token carries `sso: true` and only the SSO org in `orgs`, the refresh-token record carries `sso`, `refresh` keeps the single org, and `switch_org` refuses any other org for an SSO session. Replay: `AssertionReplayGuard` stores `saml_assertion:<org>:<sha256(id)>` in Redis with `SET NX EX <ttl>` (ttl from the assertion's NotOnOrAfter when present, else 24 h; see the review-round entry); a repeat is 401. Redis-less setups log a warning and skip the check (same stance as refresh tokens and the login throttle). Also H3 follow-ups: default ports normalised once for SP URLs and request meta, `PUBLIC_BASE_URL` validated at settings load (it has a valid default, so non-SSO setups are unaffected), nginx/docs/`.env.example` fixes.
**Why:** the core must be safe on its own since enterprise builds register the handler; a signed assertion proves identity to that org only.
**Alternatives rejected:** auto-linking by email (account takeover across orgs); a Postgres table for seen ids (a migration for a 1-hour TTL key; Redis already holds the other short-lived auth state).

## 2027-01-02 · SSO account linking hardening, review round (H4)
**What:** (1) Invite-then-SSO: `invite()` adds an existing user to the inviter's org without consent, so "existing member signs in" was not enough. SSO now refuses (403, generic) a super admin and any existing user with a membership (active or not) in an org other than the SSO org; SSO users keep exactly one org. The pending-invite path only applies when this org is the user's only membership. (2) The org-scoped auth routes (`/auth/invite`, `GET|PUT /auth/sso`, `/auth/me`) take the org from the token (`CurrentOrgId`) and the service checks an active membership there; before they used the user's oldest membership while the permission check used the token's org, so after `switch_org` org B's rights acted on org A. `/me` reports the token org and, for an SSO token, only that org. `login` and `accept_invite` still use `first_active` to pick the initial org (no token yet). (3) SSO and `invite` look users up case-insensitively (`lower(email)`); several case-duplicates are refused; `InviteRequest.email` is `EmailStr` like register. (4) Replay key TTL follows the assertion's `NotOnOrAfter` (`SamlAssertion.not_on_or_after`, epoch seconds, optional) plus 5 min skew, capped at 7 days, else 24 h. (5) `user.name` is only updated from an assertion for a user whose sole org is the SSO org. (6) `PUBLIC_BASE_URL` with a non-numeric port is rejected. Refresh records issued before this change have no `sso` flag and are treated as password sessions until they expire (`refresh_token_expire_days`).
**Why:** review of PR #158; an IdP owner must not be able to act as a user who belongs elsewhere.
**Alternatives rejected:** consent-based invites (a feature, not a stopgap); keeping `first_active` and comparing with the token (the service should not guess the org).

## 2027-01-02 · SSO lockout closed, known limit (H4 round 2)
**What:** The one-org rule lets an outsider lock an SSO user out (SSO refuses a user with a second org or a case-variant twin). So: `register` rejects an email that matches an existing one ignoring case (same message as an exact match); `invite` refuses to add an existing account to another org when that account's only org has an SSO config (so SSO users keep exactly one org; an account with 2+ orgs cannot use SSO anyway, and an attacker's own SSO config cannot block other orgs from inviting a non-SSO user). The ACS redirect goes to `{PORTAL_URL}/sso-callback` (the `(auth)` route group adds no URL segment; `/auth/sso-callback` was a 404). `find_by_email_ci` compares `lower()` on both sides in SQL.
**Known limit:** an address can still be claimed before its first SSO sign-in, by registering or inviting it, until consent-based invites or verified domains exist (next task). Existing users in more than one org, including accounts earlier versions auto-linked, get 403 at SSO until an operator fixes them (docs/deployment.md).
**Alternatives rejected:** a password reset or membership-removal API in this PR (separate feature); auto-merging case twins.

## 2027-01-02 · Consent-based invites and force_sso gaps (H5)
**What:** (1) Membership gets `pending` and a unique `invite_token` (migration `b3f7a1c9d205`; `users.invite_token` moved onto the user's oldest membership and dropped). An invite never creates an active membership: pending is `is_active=False, pending=True`, so `list_active`, `get_active`, `switch_org`, `/me`, permissions and role listings ignore it, and `org_ids_any` (used for the SSO one-org rule and the invite guard) does not count it, so an outsider's invite cannot lock an SSO user out. (2) Existing account: the invite creates a pending membership without a token; `GET /auth/invitations`, `POST /auth/invitations/{org_id}/accept|decline` act only on rows of the signed-in user (404 otherwise); accepting is refused (400) when the account's only org has an SSO config (same rule as inviting). (3) New address: inactive account plus a pending membership carrying the link token, returned to the inviting admin to hand over as before (no mail exists). `accept-invite` activates only the membership the token belongs to, clears it, and refuses a token whose account is already active (it cannot reset an active password); a second org's invite to the same address stays pending (no token), so a later accept never activates it. (4) #158 stopgaps kept: SSO still refuses accounts with a real membership elsewhere, and invite still refuses an account whose sole org has SSO; SSO accepts a pending invite only when it carries a link token for this org and the account is inactive. (5) force_sso: `login` keeps only non-forced orgs (oldest non-forced first; refuses with the SSO message when none is left); `switch_org`, `refresh` and the `/me` org list apply the same filter for password sessions; SSO sessions keep entering their forced org. (6) Portal: `PendingInvitations` (Accept/Decline) above the dashboard and chat pages.
**Why:** an invite must not put a user into an org, or give an outsider a path into an SSO account, without the user's consent; a password session reached force_sso orgs through org order and `switch_org`.
**Known limit:** the link flow trusts whoever holds the link to be the address owner (no mail, no verified domains); admins do not see pending invitations in the team list.
**Alternatives rejected:** a separate invitations table (one more join for the same three facts); tokens per existing-user invite (would again hand the inviter a secret); auto-accepting when the user signs in through the inviting org's SSO (the IdP owner would consent for the user).

## 2027-01-02 · Consent invites, review round (H5)
**What:** (1) Migration: for never-activated users holding a legacy `users.invite_token`, every active membership becomes pending (the user consented to none, and the link must not open the others); the oldest keeps the token. Downgrade turns token-holding pending rows back into active memberships and restores the user's token before deleting the other pending rows. The data SQL lives in `UPGRADE_DATA_SQL`/`DOWNGRADE_DATA_SQL` and is tested on seeded temp tables. (2) A never-activated account (inactive, only pending rows, at least one) is claimed by whoever proves the address first: `register` (own password and org) or an SSO sign-in (random password, SSO org membership created or activated). Claiming voids all link tokens on the account; other orgs' invitations stay pending and tokenless so the owner can decline them. This closes pre-registration lockout of an address by an outsider's invite. (3) Invite into, and accept of, a force_sso org is refused (400) for an account with another active membership (reachable only by SSO, which refuses multi-org accounts). (4) `/me` refuses a password session whose current org now forces SSO. (5) Docs state plainly that a link holder controls the account until email verification exists, and that access tokens/API keys of a newly forced org keep working until revoked or expired; the team page and invite response no longer promise immediate access.
**Why:** review of PR #159.
**Alternatives rejected:** leaving claimed-by-link accounts un-claimable (keeps the lockout); deleting the outsider's pending rows on claim (the owner should see and decline them).
**Backlog:** unique `(user_id, organization_id)` on `organization_members`.

## 2027-01-02 · Consent invites, review round 2 (H5)
**What:** (1) A claim of a never-activated account (register and SSO, same rule) now DELETES all its pending memberships and the role assignments for those orgs instead of keeping them pending: registering proves nothing about the invitee, so keeping the invitation let an attacker who registered first accept into the inviting org. After a claim the inviting org's link stops working; it must confirm by another channel that the person registered the address themselves before inviting again, and not re-invite otherwise (a re-invite would reach the claimer). Any new invite uses the normal accept flow. Supersedes the "stay pending and tokenless" part of the previous entry. (2) The SSO claim by an unrelated org is kept (otherwise an outsider's invite locks out the SSO owner); with (1) it gives no access to the inviting org. Recorded as a known limit: without email verification the first to prove the address owns the account and any org IdP can assert any address; verified domains per SSO config plus email verification at registration are the fix, and enterprise SSO should wait for them. (3) `upsert_sso_config` refuses `force_sso=true` for an admin with a membership (active or not, as SSO counts) in another org (they would lock themselves and the org out). (4) A register claim stores the registered email spelling. (5) The portal shows a message instead of failing when refreshing `/me` after accepting an invitation fails.
**Why:** review of PR #159, round 2.
**Alternatives rejected:** keeping pending rows on claim (access for the claimer); refusing the SSO claim (outsider invite lockout).
## 2027-01-02 · Permission guards on sensitive read routes (H6)
**What:** GET `/webhooks`, `/webhooks/{id}`, `/webhooks/{id}/deliveries` and GET `/orgs/retention` need `org:manage` (as their writes do); GET `/agents/{id}/public-tokens` needs `agents:edit`; every evaluation GET (judge configs, saved conversations, runs, scores, trends, suites, suite runs/compare, checks) takes `EvaluationReader` (`evaluation:view|evaluation:read|agents:edit`), like `/weak-spots` already did. `GET /orgs/quota` stays open to members: the usage page shows consumption to every member and only the limit editor needs `org:manage`. Built-in roles keep access: analyst holds `evaluation:read` (role_repository seed), agent_builder `agents:edit` via `agents:*`, admin `*`; the legacy `ROLE_PERMISSIONS["analyst"]` (fallback for members without a RoleAssignment) gained `evaluation:read` so legacy analysts are not locked out. Saved conversations hold chat transcripts, so end_user can no longer read any of them. `core.security.has_permission` lost its resource-wildcard branch: `expand_permissions` already expands `x:*` into concrete actions, so `f"{resource}:*" in expanded` could never match; unit tests pin the behaviour (exact or `*`). Portal: the webhooks and retention pages show only the `org:manage` notice (and do not fetch) without it, the Evaluation sidebar link and `/evaluation/*` pages need one of the evaluation read permissions.
**Why:** H1 found that any member, even end_user, could read webhook URLs (which can carry secrets), the retention policy and all evaluation data, while the writes were guarded.
**Alternatives rejected:** keeping a read-only webhook list for members (URLs may embed secrets); guarding quota usage (no secret, and the page deliberately shows it to members); adding `agents:view` checks to agent GETs (end_user needs agent list/get to chat; listed in the PR instead).

## 2027-01-02 · Read guards, review round (H6)
**What:** (1) GET `/tools` and `/tools/{id}` need `tools:view`: tool config is free-form and can hold HTTP headers such as an `Authorization` token, and it was returned unredacted to any principal. Builders (`tools:*`) and admins keep it; the tools page and the agent tool pickers are builder screens. Headers are not redacted in responses: the edit form round-trips the config, so masked values would be saved back over the real ones. (2) GET `/model-refs` and `/model-refs/{id}` return the embedded connection (base_url, key env var, last4, config) only to readers with `connections:view`; others get the model ref with `connection: null` and `connection_id`. Home/Setup, the evaluation judge picker and every member's pages list model refs, so a 403 would break them; the agent response already embeds only id/name/provider. (3) API-key scope `evaluation:write` now also grants `evaluation:view`, so a write-only key keeps its reads. (4) Legacy `org_admin` gets `evaluation:*`, so `cap_scopes_by_creator` no longer drops `evaluation:read` keys created by legacy admins (e.g. SSO-provisioned ones without a role assignment). (5) Home/Setup skip the test-suite fetch and the "Create a first test suite" step without an evaluation read permission.
**Alternatives rejected:** masking tool header values (breaks editing without a write-only-secret field); a slim `ConnectionResponse` subset (new schema for one consumer, and nothing in the portal needs the name for members).

## 2027-01-02 · Read guards, round 2 (H6)
**What:** (1) Tool headers were still reachable through knowledge tools: API tools (`tool_type: api`) can no longer be created with a `knowledge_base_id` (`ToolService.create_tool`), and GET/PUT `/knowledge/knowledge-bases/{kb}/tools` return `config: null` to callers without `tools:view`, which also covers existing rows. (2) Portal: the Tools sidebar link and `/tools` need `tools:view` (notice otherwise); the agent new/edit tool picker shows a `tools:view` note instead of "No tools yet" and does not fetch; the edit form keeps the agent's attached `tool_ids` from the agent response, so saving does not detach them. (3) `_is_admin` (what keeps a `*` API key a `*` key) compares against the legacy org_admin set as it was before `evaluation:*` joined it (`_ORG_ADMIN_CORE`), so a custom role that copied that set still counts as an admin. (4) The custom-role fallback unit test uses a marker permission no legacy role holds.
**Why:** review of PR #160.
**Alternatives rejected:** `_is_admin` = `org:manage` only (a custom role with just `org:manage` would turn its `*` key into a full-access key, an escalation); redacting only headers (the whole config is type-specific and free-form).

## 2027-01-02 · KB tool routes are for rag tools only (H8)
**What:** PUT and DELETE `/knowledge/knowledge-bases/{kb}/tools/{tool}` refuse `tool_type: api` with a validation error that points to `/tools` (`KnowledgeService._get_kb_tool`). Other update paths checked: `/tools` PUT already runs `validate_api_tool_config` on the merged config; agent creation/ship, manifest apply and packs only create `rag` tools or reference tool ids and never write API config.
**Why:** review of PR #160. A legacy KB-linked API tool could be redirected by any `knowledge:edit` caller (e.g. a `knowledge:write` key): config is merged, so the stored `Authorization` header stayed and went to the attacker's URL, and the route skipped validation.
**Alternatives rejected:** requiring `tools:edit` on top of `knowledge:edit` for API tools in the KB route (keeps a second, confusing way to edit API tools); a migration unlinking legacy API tools from KBs (data change, the guard covers them).
