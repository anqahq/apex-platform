# E0B: CI baseline green

Factory: epic `apex-rebuild` · feature `e0b-ci-baseline` (branch `feature/e0b-ci-baseline`)
Run by: factory, **after E0-S3** puts the workflows in place.

## Goal

Every check in CI passes on `main`, so the factory's pull requests can be held to
required checks. The tests exist but have never run in CI, and many have drifted from
the code. Fix the shared root causes first; fix individual tests after.

## Measured baseline (2026-12-24)

Run locally in the `chat_assistant-apex` image against pgvector Postgres + Redis, with
the same commands as `.github/workflows/backend.yml`:

| Check | Result | Root cause |
|---|---|---|
| ruff | **~120 errors** with ruff's default rules (now explicit in `pyproject.toml`); 1137 under a broader rule set | Lint never enforced |
| mypy | **110 errors in 33 files** | Type check never enforced |
| ruff/mypy in CI | **would not start** | Neither is in `apex` dev dependencies; `poetry run ruff` fails |
| unit | **collection error** + 4 failures (116 pass) | `tests/unit/ml/test_evaluation_judge.py` imports removed `_create_judge_model`; failures in `test_evaluation_service.py`, `test_vector_store_multi_kb.py` and others |
| alembic upgrade head | passes | |
| integration | **38 failed, 5 errors, 13 passed** | (1) 26× `asyncpg InterfaceError: another operation is in progress`: module-scoped `client` fixture shares the app's global engine across event loops; (2) 10× tests assign `settings.is_enterprise`, now a read-only property; (3) 5× registration emails on special-use domains (`@test.com`/`.local`) rejected by email-validator → 422 |
| conduit | 172 pass, 21 errors | `httpx_mock` fixture missing: CI must install Conduit's dev dependencies (`pytest-httpx`) |
| portal lint | passes | |
| portal build | **fails** | `@/components/ui/{switch,alert-dialog,badge}` are imported but were never created (shadcn components missing). Until 2026-12-24 the root `.gitignore` rule `lib/` also hid `portal/src/lib/`, so 11 portal files had never been committed |
| portal type-check | **27 errors** | `settings/usage` (11), `settings/audit-logs` (7), `settings/retention` (7), `settings/roles` (1), `ExportPanel.tsx` (1). Usage page reads fields from the Axios response instead of `.data`, so it is likely broken at runtime too |

## Tasks

### T1: Integration test infrastructure
Outcome: pull-request
Depends on: none
Scope:
- Fix the event-loop / connection sharing behind
  `cannot perform operation: another operation is in progress`: one event loop per
  test session (`asyncio_default_fixture_loop_scope` / `loop_scope="session"`
  consistently for the `client` fixture and tests), or a per-test engine with
  `NullPool`, or dependency-override `get_db`. Pick the simplest that makes tests
  independent; explain the choice in `DECISIONS.md`.
- Test emails use a non-reserved domain (e.g. `example.com` is also special-use, so
  check what email-validator accepts, or set `check_deliverability=False`/
  `test_environment=True` in the test settings).
Done when:
- The 26 `InterfaceError` and 5 `422` failures are gone; remaining failures are
  listed in the PR description by cause.

### T2: Fix drifted tests
Outcome: pull-request
Depends on: T1
Scope:
- Tests that set `settings.is_enterprise`: patch the underlying setting or the
  property via `monkeypatch`, not assignment.
- `test_evaluation_judge.py`: update to the current judge API.
- Remaining unit and integration failures: fix the test when the code is right, fix
  the code when the test shows a real bug, and say which in the PR.
Done when:
- `pytest tests/unit` and `pytest tests/integration` pass against Postgres + Redis.

### T3: Lint to zero
Outcome: pull-request
Depends on: none
Scope:
- Add `ruff` and `mypy` to `apex` dev dependencies (pin versions).
- `ruff` and `mypy` are already pinned in dev dependencies and the default rule set
  is explicit in `pyproject.toml` (done 2026-12-24).
- Fix the ~120 errors under the default rules (`ruff check --fix` for safe fixes,
  then by hand). Then consider widening the rule set (e.g. `I`, `B`, `UP`) in a
  separate commit, recording the choice.
Done when:
- `backend-lint` passes in CI.

### T4: mypy to zero
Outcome: pull-request
Depends on: T3
Scope:
- Fix the 110 mypy errors (many are `Optional` access like
  `knowledge.py:872 "Tool | None" has no attribute "updated_at"`, which are real
  bugs). Split by package if it does not fit one step.
Done when:
- `poetry run mypy src/apex --ignore-missing-imports` passes.

### T5: Portal type errors and production build
Outcome: pull-request
Depends on: none
Scope:
- Add the missing shadcn/ui components `switch`, `alert-dialog` and `badge` to
  `portal/src/components/ui/` (with their Radix dependencies), matching the style of
  the existing ones.
- Fix the 27 `tsc --noEmit` errors in `settings/usage`, `settings/audit-logs`,
  `settings/retention`, `settings/roles` and `ExportPanel.tsx`
  (`DialogTrigger` missing from `@/components/ui/dialog`; add it from shadcn).
Done when:
- `npm run type-check` and `npm run build` pass.

### T6: Conduit tests in CI (operator)
Outcome: report
Depends on: none
Scope:
- Report the workflow job that installs Conduit with its dev dependencies and runs
  its tests, until E3 removes Conduit.
Done when:
- The report contains a ready-to-paste workflow diff.
