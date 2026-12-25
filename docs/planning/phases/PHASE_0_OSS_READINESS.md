> Historical: Conduit was replaced by the Apex AgentRuntime (LangGraph) in E3, see docs/planning/rebuild/E3_AGENT_RUNTIME.md.

# Phase 0 — Open Source Readiness

**Goal:** Make the repo safe and polished to push public. One-time pre-launch checklist.
**Estimated effort:** 1–2 weeks
**Blocks:** Phase 5.1 (GitHub launch), everything customer-facing

---

## 0.1 Secrets & history audit

Before the repo goes public, the git history must be clean and no secrets may exist anywhere in tracked files.

- [ ] Search for secrets in git history:
  ```bash
  git log --all --full-history --diff-filter=A -- "*.env" "*.key" "*.pem"
  git grep -i "api_key\|secret\|password\|token" $(git log --pretty=format:%H)
  ```
- [ ] If anything found: use `git-filter-repo` to scrub history (`pip install git-filter-repo`)
- [ ] Audit `.env.example` — every key must be documented, no real values
- [ ] Confirm `*.env`, `*.pem`, `*.key`, `.env.local` are in `.gitignore`
- [ ] Audit `docker-compose.yml` and `docker-compose.external-db.yml` for hardcoded credentials
- [ ] Confirm no internal hostnames, internal URLs, or private infrastructure references in code or comments

**Acceptance criteria:** `git log -p | grep -i "api_key\|secret\|password"` returns nothing sensitive.

---

## 0.2 Org isolation audit

Every route that accepts a resource ID must verify that resource belongs to the caller's organization. A missing check means org A can read or modify org B's data.

- [ ] Grep all route files for bare `repo.get_by_id(` calls without an org check:
  ```bash
  grep -rn "get_by_id(" apex/src/apex/api/v1/routes/ --include="*.py"
  ```
- [ ] For each hit, confirm there is a corresponding `get_by_id_and_organization(` or an explicit org_id filter
- [ ] Check nested resource access (e.g. getting scores for a run — does the run belong to the org?)
- [ ] Add an integration test: create resource as org A, attempt to access it as org B, assert 404
- [ ] Document the pattern in `CONTRIBUTING.md`: every repo method that fetches by ID must include an org_id parameter

**Files to audit:**
```
apex/src/apex/api/v1/routes/agents.py
apex/src/apex/api/v1/routes/knowledge.py
apex/src/apex/api/v1/routes/tools.py
apex/src/apex/api/v1/routes/connections.py
apex/src/apex/api/v1/routes/model_refs.py
apex/src/apex/api/v1/routes/evaluation.py
apex/src/apex/api/v1/routes/monitoring.py
```

---

## 0.3 Licensing

- [ ] Add `LICENSE` file at repo root — Apache 2.0 text
- [ ] Add `ENTERPRISE_LICENSE.md` — plain English description of what is and isn't covered by the community license, and how to obtain an enterprise license
- [ ] Add `CONTRIBUTING.md` — how to report bugs, submit PRs, coding conventions, CLA or DCO requirement
- [ ] Add `CODE_OF_CONDUCT.md` — Contributor Covenant is standard
- [ ] Verify `conduit/` has its own `LICENSE` file (Apache 2.0)

**Why Apache 2.0 and not MIT:** Apache 2.0 includes a patent grant clause, which matters for enterprise legal teams. Avoid AGPL — it scares corporate contributors and self-hosters.

---

## 0.4 Enterprise license gate

The mechanism that separates community from enterprise features. Must be in place before any enterprise feature is shipped.

- [ ] Add `APEX_LICENSE_KEY` to `apex/src/apex/core/config.py` (optional env var)
- [ ] Add `is_enterprise: bool` to `Settings` — validated by checking the key format/signature (a simple HMAC-signed string is enough to start; full license server later)
- [ ] Add `require_enterprise` FastAPI dependency in `apex/src/apex/api/dependencies.py`:
  ```python
  def require_enterprise():
      if not settings.is_enterprise:
          raise HTTPException(
              status_code=403,
              detail="This feature requires an Apex Enterprise license."
          )
  ```
- [ ] Wire `require_enterprise` onto the first enterprise route as proof-of-concept (SSO config endpoint in Phase 3.1)
- [ ] Portal: when an enterprise feature is accessed without a license, show an upgrade prompt rather than a raw 403

---

## 0.5 GitHub Actions CI

A public repo without CI looks unmaintained. Keep it simple.

- [ ] `.github/workflows/backend.yml` — on PR: `poetry install`, `ruff check`, `mypy`, `pytest tests/unit`
- [ ] `.github/workflows/frontend.yml` — on PR: `npm ci`, `npm run lint`, `npx tsc --noEmit`
- [ ] `.github/workflows/docker.yml` — on push to main: build Docker image, confirm it starts
- [ ] Add status badges to README

---

## 0.6 Public-ready documentation

The README is the product page for a developer evaluating Apex. It must answer: what is this, why should I care, how do I run it, what does it cost?

- [ ] Rewrite root `README.md` sections:
  - Hero: one-sentence description + key differentiators (agent builder + eval loop + monitoring)
  - Screenshot or demo GIF of the portal
  - Quick start (4 steps: clone, copy .env, docker compose up, open browser)
  - Features table: community vs. enterprise
  - Links to full docs
- [ ] Add GitHub issue templates: `bug_report.md`, `feature_request.md`
- [ ] Add `SECURITY.md` — how to report vulnerabilities privately
- [ ] Add `docs/` folder with:
  - `architecture.md` — the layer diagram + data model summary
  - `deployment.md` — production deployment guide (env vars, reverse proxy, TLS)
  - `api.md` — overview of API routes with example curl commands

---

## 0.7 Pre-launch smoke test

Run this manually before pushing the repo public:

- [ ] `docker compose down -v && docker compose up -d` from scratch — confirm clean startup
- [ ] Register a new org, create an agent, upload a document, chat, save a conversation, run an eval, check monitoring
- [ ] Confirm `.env.example` is complete enough to get the above working
- [ ] Run `pytest tests/` — all tests pass
- [ ] `npx tsc --noEmit` — zero errors (fix the two pre-existing errors in knowledge page and ConsumerChat)
