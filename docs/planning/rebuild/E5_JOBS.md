# E5: Postgres jobs, one worker

Factory: epic `apex-rebuild` · feature `e5-jobs` (branch `feature/e5-jobs`)

## Goal

Background work is durable and retryable: jobs live in a Postgres table, claimed with
`SELECT … FOR UPDATE SKIP LOCKED`, and one worker process runs every job type.
Conversation state moves to Postgres. Redis stays only for counters and short-lived
tokens (rate limits, login lockout, refresh tokens, quota counters).

## Facts (2026-12-24)

- `apex/src/apex/queue.py`: Redis lists with `RPUSH` / `BLPOP` for evaluation runs
  and webhook deliveries. `BLPOP` removes the job before it is processed, so a worker
  crash mid-job loses it (at-most-once).
- Four worker processes in `docker-compose.yml`: `apex.worker` (eval; also triggers
  retention daily via Redis key `apex:retention:last_run`), `apex.schedule_worker`,
  `apex.webhook_worker`, plus `apex.retention_worker` logic.
- Conversation state: `apex/src/apex/storage/conversation_state_store.py` (Redis,
  TTL 1 day) behind `CONVERSATION_STATE_BACKEND`.
- Redis also used by `api/rate_limit.py`, `api/v1/routes/auth.py` (refresh tokens,
  brute-force lockout), `services/quota_service.py`. These stay.
- The three worker containers report `unhealthy` in the local stack (2026-12-24);
  check why while doing T3.

## Tasks

### T1: Job table and repository
Outcome: pull-request
Depends on: none
Scope:
- Alembic migration for `jobs` (id, type, payload JSONB, status
  queued|running|succeeded|failed|dead, attempts, max_attempts, run_after,
  locked_by, locked_until, last_error, organization_id, timestamps) with an index
  on (status, run_after).
- `JobRepository`: `enqueue`, `claim(worker_id, types, lease_seconds)` using
  `FOR UPDATE SKIP LOCKED`, `complete`, `fail` (exponential backoff, dead after
  max_attempts), `release_expired_leases`.
- Enqueue inside the caller's transaction (job exists only if the work's data does).
Done when:
- Integration tests: two concurrent claimers never get the same job; a failed job is
  retried after backoff; an expired lease is reclaimed.

### T2: Single worker with a declarative handler registry
Outcome: pull-request
Depends on: T1
Scope:
- `apex/src/apex/jobs/`: `HANDLERS: dict[str, Handler]` registry, a worker loop
  (claim → run handler → complete/fail), graceful shutdown on SIGTERM, a health
  endpoint or heartbeat file for Docker health checks.
- Periodic jobs (retention, schedules) declared in one table of
  `(job_type, interval)` and enqueued idempotently by the worker.
Done when:
- Unit tests for the registry dispatch and periodic enqueue logic.

### T3: Move eval runs and webhook deliveries to the job table
Outcome: pull-request
Depends on: T2
Scope:
- Replace `enqueue_evaluation_run` / `enqueue_webhook_delivery` and their
  consumers with job handlers; keep the handlers' business logic unchanged.
- Move schedule and retention loops into periodic jobs.
- `docker-compose.yml`: one `apex-worker` service replaces the three worker
  services; fix health checks.
Done when:
- E2 evaluation contract test passes with the new worker; `queue.py` is deleted.

### T4: Conversation state in Postgres
Outcome: pull-request
Depends on: T1
Scope:
- Postgres-backed conversation state store with the same interface; expiry handled
  by a periodic cleanup job instead of Redis TTL.
- Default `CONVERSATION_STATE_BACKEND=postgres`; remove the Redis backend once the
  chat contract tests pass on Postgres.
Done when:
- Chat contract tests pass; multi-turn history survives an API restart.
