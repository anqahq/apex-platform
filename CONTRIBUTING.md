# Contributing to Apex

Thanks for your interest in contributing. This document covers how to report
bugs, propose features, and submit pull requests.

---

## Reporting bugs

Open a GitHub issue using the **Bug Report** template. Include:

- Steps to reproduce
- Expected vs. actual behaviour
- Apex version / commit SHA
- Relevant logs (redact any API keys or passwords)

For security vulnerabilities, **do not open a public issue** — see [SECURITY.md](SECURITY.md).

---

## Proposing features

Open a GitHub issue using the **Feature Request** template before writing code.
Large features benefit from alignment on scope before implementation starts.

---

## Submitting pull requests

1. Fork the repo and create a branch off `main`.
2. Follow the coding rules below.
3. Add or update tests for any changed behaviour.
4. Run the full test suite locally (see below).
5. Open a PR against `main` with a clear description of what and why.

PRs that touch `apex/` or `portal/` must include a
`docs/DECISIONS.md` entry (see the commit-msg hook in `scripts/setup-hooks.sh`).
Trivial changes (typo, comment, formatting) can use `[skip-log]` in the commit
message to bypass the hook.

---

## Development setup

```bash
# Install hooks (required for contributors)
./scripts/setup-hooks.sh

# Full stack
docker-compose up -d

# Backend (FastAPI, port 8000)
cd apex && poetry install && poetry run uvicorn apex.api.main:app --reload

# Frontend (Next.js, port 3000)
cd portal && npm install && npm run dev

# Job worker (evaluation, webhooks, schedules, retention)
cd apex && poetry run python -m apex.worker
```

---

## Running tests

```bash
# Backend unit tests
cd apex && poetry run pytest tests/unit

# Backend integration tests (requires running Postgres + Redis)
cd apex && poetry run pytest tests/integration

# Frontend type check
cd portal && npm run type-check

# Frontend lint
cd portal && npm run lint
```

---

## Coding conventions

### Backend (apex/)

- `async def` for all I/O — database, Redis, HTTP, file operations.
- SQL only in `apex/src/apex/repositories/`. Never in routes or services.
- LLM calls only in `apex/src/apex/services/` via `apex.runtime` (`AgentRuntime`). Never in repositories.
- Routes only validate input and delegate to services.
- Pydantic for all external input (request bodies, LLM responses, tool schemas).
- Type hints required. `mypy` is run on `apex/src/apex`.

### Multi-tenancy / org isolation (critical)

Every repository method that fetches a resource by ID **must** accept an
`org_id` parameter and include it in the query. Never expose bare
`get_by_id(id)` without an org check — it is a cross-tenant data leak.

Pattern:
```python
# Correct
async def get_by_id(self, id: UUID, org_id: UUID) -> Model | None:
    ...

# Never do this in routes or services
repo.get_by_id(id)  # missing org_id
```

### Frontend (portal/)

- Server Components by default; add `"use client"` only for interactivity or hooks.
- TanStack Query for server state; Zustand for UI state (sidebar, modals, auth).
- No direct `fetch()` — use the typed API client in `portal/src/lib/api/`.

### General

- No AI as commit author — human stays as author.
- No comments explaining *what* the code does — well-named identifiers do that.
- One short comment is OK for non-obvious *why* (hidden constraint, workaround, invariant).
- No over-engineering — no helpers for one-time ops, no hypothetical future abstractions.

---

## Contributor License Agreement

By submitting a pull request you certify that your contribution is your own
original work and that you have the right to license it under the GNU AGPL-3.0
(the project's licence), so contributions are inbound = outbound. No separate CLA
is required.
