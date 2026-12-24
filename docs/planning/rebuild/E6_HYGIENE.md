# E6: Platform hygiene

Factory: epic `apex-rebuild` · feature `e6-hygiene` (branch `feature/e6-hygiene`)

## Goal

Maintained, boring dependencies and consistent error handling: modern JWT and password
hashing, one async DB driver, no internal error text returned to clients, and the
remaining fat route modules thinned the same way as E1.

## Facts (2026-12-24)

- `apex/src/apex/core/security.py` uses `python-jose` (JWT) and `passlib[bcrypt]`.
  passlib is unmaintained and has known breakage with bcrypt ≥ 4.1.
- `apex/migrations/env.py` converts the asyncpg URL to `postgresql://` and uses
  psycopg2 for migrations; the app uses asyncpg.
- Route sizes: `evaluation.py` 1049 lines, `auth.py` 833, `agents.py` 630.
- `apex/src/apex/services/pii_detector.py` is a homemade detector (has unit tests).

## Tasks

### T1: PyJWT + pwdlib (argon2) with rehash on login
Outcome: pull-request
Depends on: none
Scope:
- Replace python-jose with PyJWT for encode/decode (same claims, algorithm,
  expiry). Replace passlib with pwdlib: argon2 for new hashes, bcrypt verifier for
  existing ones; on successful login with a bcrypt hash, rehash to argon2.
- Remove `python-jose`, `passlib` from `pyproject.toml`.
Done when:
- Existing `tests/unit/utils/test_security.py` passes; new tests: an old bcrypt hash
  still logs in and is upgraded; tokens issued before the change still verify.

### T2: One async driver for migrations
Outcome: pull-request
Depends on: none
Scope:
- Run Alembic with the async engine (Alembic's async `env.py` pattern using
  asyncpg) and remove `psycopg2-binary`.
Done when:
- `alembic upgrade head` on an empty database and `alembic downgrade -1` work in CI;
  psycopg2 is no longer a dependency.

### T3: No internal error text in API responses
Outcome: pull-request
Depends on: none
Scope:
- Find every place that puts `str(e)` (or exception text) into an HTTP response
  (`grep -rn "str(e)" apex/src/apex/api`); log with a request id and return a
  generic message. The global handler in `apex/src/apex/api/main.py` includes the
  request id in the body.
Done when:
- A test triggers an unexpected error and asserts the body has no exception text.

### T4: Thin evaluation routes
Outcome: pull-request
Depends on: E1 merged (reuse its dependency and error-handler pattern)
Scope:
- Apply the E1 pattern to `routes/evaluation.py`: shared ownership dependencies,
  logic into `EvaluationService`, response mapping as pure functions.
Done when:
- No repository import or business logic in the route module; E2 evaluation
  contract tests pass.

### T5: Thin auth and agents routes
Outcome: pull-request
Depends on: T4
Scope:
- Same for `routes/auth.py` and `routes/agents.py`. Split into two tasks if one
  does not fit a step.
Done when:
- E2 contract tests pass; route modules hold no business logic.

### T7: Dependency upgrade triage
Outcome: report
Depends on: none
Scope:
- Dependabot reported 367 open alerts on 2026-12-24 (9 critical, 141 high, 172
  medium, 45 low) and opened PRs for major upgrades (Next 14 → 16, pypdf 4 → 7,
  redis-py 5 → 8, zod 3 → 4, vite 5 → 8, lucide-react, @hookform/resolvers).
  Automatic security-fix PRs are switched off; alerts stay on.
- Group alerts by package; mark which are reachable in Apex; propose an upgrade
  order (critical/high first, majors as their own tasks), noting packages that E3
  (Conduit removal), E4 (sentence-transformers) or E7 (scope cut) will remove anyway.
Done when:
- The report lists each critical/high alert with package, fix version, whether it is
  reachable, and the proposed task that fixes it.

### T6: PII detection decision
Outcome: report
Depends on: none
Scope:
- Compare the current `pii_detector.py` with Microsoft Presidio on the existing
  unit-test cases plus 20 new examples (emails, phones, card numbers, names in
  free text): detection quality, dependency size, latency.
Done when:
- Report recommends keep, replace with Presidio, or remove, with numbers.
