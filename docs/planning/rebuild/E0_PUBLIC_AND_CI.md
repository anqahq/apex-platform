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
most backend checks and the portal type-check failed. Only passing checks were required
at first; each other check was to become required when E0B fixed it.

**Ratchet complete (2026-12-24):** E0B (feature PR #25) turned every check green, and all
twelve are now required, both in branch protection on `main` and in the factory pipeline's
`checks` step: `backend-lint`, `backend-typecheck`, `backend-unit`, `backend-migrations`,
`backend-integration`, `conduit-tests`, `frontend-lint`, `frontend-type-check`,
`frontend-build`, `gitleaks`, `codeql (python)`, `codeql (javascript-typescript)`.
Branch protection: pull request required (0 approvals), no force pushes or deletion,
admins may bypass. `docker-smoke` runs on `main` only and is not a PR check.

Repository security: secret scanning with push protection, Dependabot alerts,
private vulnerability reporting. Dependabot opens no PRs until the triage in E6-T7
(security-fix PRs off, version-update limit 0); the 22 PRs it opened on 2026-12-24
were closed. Alerts stay on.

## Operator steps (done 2026-12-24)

- Repo registered with the factory as `apex-platform`; Factory GitHub App installed;
  snapshot built; pipeline requires all twelve checks and merges task PRs into
  `feature/**` branches.
- `apex-rebuild` epic filed; E0B finished. Remaining features are filed one at a time
  from this folder.
