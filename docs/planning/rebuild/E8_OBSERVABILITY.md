# E8: Observability and operations

Factory: epic `apex-rebuild` · feature `e8-observability` (branch `feature/e8-observability`)

## Goal

Every request and LLM call can be traced (latency, tokens, cost, tool calls), the stack
reports real health, and data can be backed up and restored. All with free,
self-hosted components.

## Facts (2026-12-24)

- Logging: `LLMMessageLoggingInterceptor` (DEBUG) and a request-logging middleware in
  `apex/src/apex/api/main.py`. `chat_event_repo` records per-chat usage rows.
- Monitoring routes/service exist (`routes/monitoring.py`, `services/monitoring_service.py`).
- No backup/restore tooling in `scripts/`; no alerting.
- `/health` exists (used by the Docker CI workflow).

## Tasks

### T1: OpenTelemetry tracing for API, DB and HTTP
Outcome: pull-request
Depends on: none
Scope:
- OpenTelemetry SDK with FastAPI, SQLAlchemy and httpx instrumentation; OTLP
  exporter configured by env, disabled when unset. Request id = trace id in logs.
Done when:
- With an OTLP endpoint set, a chat request produces one trace with DB and HTTP spans
  (verified by a test using the in-memory span exporter).

### T2: LLM tracing with self-hosted Langfuse
Outcome: pull-request
Depends on: E3-T4 (LangGraph runtime)
Scope:
- Optional `langfuse` services in a `docker-compose.observability.yml`; the runtime
  sends traces per run (model, tokens, latency, tool calls, org/agent tags) when
  `LANGFUSE_*` env vars are set. Check current Langfuse self-hosting requirements.
Done when:
- A chat run appears in Langfuse with aggregated token usage matching `RunResult.usage`.

### T3: Real health and readiness checks
Outcome: pull-request
Depends on: none
Scope:
- `/health/live` (process up) and `/health/ready` (DB, Redis, embedding service
  reachable, migrations at head). Docker health checks use them for API and worker.
Done when:
- Tests for ready = false when a dependency is down (mocked).

### T4: Backup and restore scripts
Outcome: pull-request
Depends on: none
Scope:
- `scripts/backup.sh` (pg_dump custom format, timestamped, retention count) and
  `scripts/restore.sh`, plus a documented restore drill in `docs/deployment.md`.
Done when:
- The drill (backup → drop → restore → app healthy) is documented with the exact
  commands and was run once locally.
