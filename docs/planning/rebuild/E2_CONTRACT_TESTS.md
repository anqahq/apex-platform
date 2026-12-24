# E2: Contract tests

Factory: epic `apex-rebuild` · feature `e2-contract-tests` (branch `feature/e2-contract-tests`)

## Goal

Black-box tests pin the behavior of the core user journeys, so that E3 (runtime swap),
E4 (retrieval), E5 (jobs) and E7 (scope cut) can change internals and prove nothing
user-visible broke. Tests run in CI against real Postgres + pgvector + Redis, with a
deterministic **mock LLM** and a **fake embedding function**, so no API keys are needed.

## Facts

- Integration fixtures: `apex/tests/integration/api/conftest.py` (`client` via
  `httpx.ASGITransport`, `register_and_login`); tests skip unless `DATABASE_URL` is set.
- CI (`.github/workflows/backend.yml`) provides Postgres (pgvector/pg16) and Redis.
- Conduit ships a Mock provider; after E3 the mock lives behind `AgentRuntime`.
- `ChatService` builds the model from `Connection` + `ModelRef` via
  `apex/src/apex/services/model_factory.py::create_conduit_model`.

## Tasks

### T1: Deterministic test doubles for LLM and embeddings
Outcome: pull-request
Depends on: none
Scope:
- A test-only way to make chat use a scripted model: e.g. a `mock` provider accepted
  by `create_conduit_model` when `settings.environment == "test"`, whose replies
  (plain text, or a tool call then text) are given in the ModelRef `config`.
- A fake embedding service (hash-based, fixed 384 dims) selectable by config, so
  ingestion and search run without downloading a model.
- Fixtures: `org_with_agent` (org, connection, model ref, agent), `kb_with_docs`.
Done when:
- An integration test can create an agent and chat without network access or keys.
- The fakes cannot be enabled outside the test environment (unit test proves it).

### T2: Contract tests: chat journey
Outcome: pull-request
Depends on: T1
Scope:
- `tests/integration/contracts/test_chat_contract.py`: create agent → chat → response
  shape; multi-turn conversation keeps history; agent with a KB tool triggers one
  tool call and returns text; usage fields present; unauthorized and cross-org
  requests rejected.
- Assert on response schema and status codes, not on internal calls.
Done when:
- Tests pass in CI on the current code (Conduit runtime).

### T3: Contract tests: knowledge journey
Outcome: pull-request
Depends on: T1
Scope:
- Create KB → upload text and a small PDF/DOCX fixture → documents reach `ready`
  (await the background task or call the finalize function directly) → search
  returns the uploaded chunk first for an exact-phrase query → delete document →
  search no longer returns it → delete KB.
Done when:
- Tests pass in CI on the current code.

### T4: Contract tests: evaluation journey
Outcome: pull-request
Depends on: T1
Scope:
- Create judge config → create evaluation run over a saved conversation → process the
  job (call the worker's handler function directly, not via Redis) → scores exist →
  human review endpoint updates a score.
Done when:
- Tests pass in CI on the current code, and the job handler is callable without a
  running worker process.

### T5: Make integration + contract tests required in CI (operator)
Outcome: report
Depends on: T2, T3, T4
Scope:
- Report the exact workflow change needed (job, env, command) so the operator can
  apply it under `.github/workflows/` and mark the check required. The factory
  cannot push workflow files.
Done when:
- The report contains a ready-to-paste workflow diff and the check name to require.
