# E0: Public repo + CI

Run by: **operator + local agent**, not the factory. This workstream changes repository
settings and `.github/workflows/`, which the factory may not do.

## Goal

Apex lives in a public repository with no secrets in its history, free CI on every push
and pull request, required checks that the factory's pull requests must pass, and a
path to a green baseline.

## Done (2026-12-24)

- Fresh repository with a single import commit. Earlier history is kept in a private
  archive; internal business and review documents were not carried over.
- `gitleaks` scan of the full earlier history and of the imported tree. The one finding
  (a local widget token in `portal/widget/test.html`) is replaced by a placeholder.
- Lint and type-check tools added to `apex` dev dependencies (they were missing, so the
  old backend workflow could never have passed its lint step).
- Workflows:
  - `backend.yml`: `lint`, `typecheck`, `unit`, `integration` (Postgres + pgvector +
    Redis, `alembic upgrade head`), `conduit`. Runs on push to `main` and on pull requests.
  - `frontend.yml`: `lint`, `type-check`, `build` + widget size budget.
  - `docker.yml`: full-stack build and `/health` smoke test.
  - `security.yml`: gitleaks; `codeql.yml`: CodeQL for Python and TypeScript.
  - `dependabot.yml`: pip, npm, GitHub Actions, Docker.

## Ratchet

The checks were measured on 2026-12-24 (see [E0B_CI_BASELINE.md](E0B_CI_BASELINE.md)):
most backend checks and the portal type-check fail. Only checks that pass are marked
required in branch protection; each other check becomes required when E0B fixes it.

## Remaining operator steps

- Branch protection on `main`: pull request required, required checks = the passing
  ones, no force pushes.
- Register the repo with the factory (`project add-url`) and give the Factory GitHub App
  access to it; set the project pipeline's `checks` to the required checks.
- File the `apex-rebuild` epic and its features from this folder.
