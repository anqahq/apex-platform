# Quality loop: positioning and plan

**4 features, 17 tasks** (first-run 4, agent-ci 5, improve-loop 3, packs 5).
Factory epic: `quality-loop`. Feature branches: `feature/<feature-name>`.

Status: agreed with the operator 2027-01-02, not started. This is the plan of record after
[`../rebuild/`](../rebuild/README.md) (done).

## Positioning

> **Apex: self-hosted chat agents over your own documents, with a built-in quality loop.
> Every change is tested before it ships, and every weak spot becomes a suggested fix.**

- **For:** teams with private data (HR, IT help, support, clinics, law firms) who want to run an agent
  themselves and prove it answers well.
- **Not:** a visual workflow builder, a plugin marketplace, a long integration list, or a tracing tool
  (operator, 2027-01-02: "i agree i dont want that"; on a visual builder: "im not gonna do this").
- **Why it can win:** Dify, Langflow and AnythingLLM are builders with no version-to-version test suites
  in what their docs show; Langfuse evaluates but runs no agents; Flowise is archived (competitor report,
  Factory task cd53ff76-c32, 2027-01-02). Apex already has judge, human review, suites and weak-spot
  clustering in one AGPL product with no paid tier.

Four directions, all agreed by the operator on 2027-01-02:

1. **Agents that get better by themselves**: weak spot → suggested fix → regression run → before/after →
   a person clicks ship.
2. **CI for agents**: every prompt or knowledge change gets an automatic test run, a score diff and a
   pass/fail gate; a CLI and a GitHub Action.
3. **Ready-made verticals, free, plus a place to add your own**: *packs*, plain-file folders (agent config,
   documents, judge config, test cases). No code, no hosted marketplace. Ours live in `packs/`; anyone
   installs a pack from a folder, a git URL (CLI) or a zip (portal).
4. **Simplest self-hosting**: one command, no hand-made secrets, local model by default (the installer asks
   "local (Ollama) or cloud key").

## Operator decisions (2027-01-02)

Operator in the apex supervisor thread: "for the questions i will go with your recommendation".

| # | Question | Decision |
|---|---|---|
| Q1 | What is "a place to add plugins"? | Packs = plain-file folders, data only, install from folder / git URL / zip, ours in `packs/`, no hosted marketplace. |
| Q2 | What does "by themselves" mean? | Apex suggests and tests a fix; a person clicks ship. No auto-ship. |
| Q3 | Default model | Installer asks: local (Ollama, small model) or paste a cloud key. |
| Q4 | Agent config as files for CI | Yes: `apex.yaml` in the user's repo; the Action pushes it as a draft, runs suites, comments the diff, fails on regression. Same format as packs. |
| Q5 | First verticals | HR / employee policy assistant, IT helpdesk. |
| Q6 | Publish images | Yes: `ghcr.io/anqahq/apex-api` and `ghcr.io/anqahq/apex-portal`, workflow with `packages: write` (permission change approved by these words). |
| — | Agent versioning | Always on (no longer an `APEX_FEATURES` switch): drafts and ship depend on it. |

## Facts this plan rests on (read from `main`, 2027-01-02)

- **Suite runs do not ask the agent again.** `POST /evaluation/test-suites/{id}/run`
  (`apex/src/apex/api/v1/routes/evaluation.py:372`) builds items from `SavedConversation.messages`, and
  `EvaluationService._resolve_from_saved_conversation` judges that frozen snapshot. A prompt or knowledge
  change cannot move a suite score today. Feature `agent-ci` adds **replay**.
- Agent versions snapshot a config dict (`AgentService._snapshot_config`: system_message, model_ref_id,
  tool_ids, knowledge_base_ids, guardrail/pii config, temperature, max_tokens, max_iterations, config) and
  `restore_version` applies one. Drafts reuse this shape. Versions are behind `require_feature("agent_versioning")`
  (`routes/agents.py:219-245`).
- `ChatService._chat` loads the agent from the DB (`agent_repo.get_with_tools`) and reads system_message,
  model_ref, agent_tools, guardrail_config, temperature, max_tokens, max_iterations from it.
- Weak spots (`services/weak_spot_service.py`) are KMeans clusters computed per request; the "theme" is the
  representative preview text, and clusters have no stored id.
- `docker-compose.yml` is a dev stack: every image builds from source, source is mounted, the portal runs
  `Dockerfile.dev`. `portal/Dockerfile` (standalone Next build) exists but is unused by compose. The API
  base is baked at build time (`portal/src/lib/api/client.ts:3`, `NEXT_PUBLIC_API_URL`), so one published
  portal image cannot serve every host as is.
- Install today: copy `.env`, hand-make `SECRET_KEY`, `POSTGRES_PASSWORD`, `APEX_ENCRYPTION_KEY` (Fernet),
  `docker compose up`, register, create connection, create model ref, create agent, chat (README Quick start).
- First run today: register lands on `/home`, an empty placeholder (`portal/src/app/(dashboard)/home/page.tsx`);
  the wizard (`portal/src/components/setup/OnboardingWizard.tsx`) is only linked from the sidebar, has
  no model-ref step, and locks later steps behind a document upload.
- Ollama and OpenAI-compatible connections are keyless (`runtime/providers.py`); a compose-service base URL
  needs `APEX_ALLOW_PRIVATE_MODEL_URLS=true`.
- API tools can use any HTTP method (`services/api_tool_service.py`). Replaying a conversation must not fire
  real write calls.
- Org API keys with scopes exist (`core/security.py`, `/api-keys`), which is what the CLI and Action use.
- `Tool.name` is unique across the whole table (`models/tool.py:22`), not per org: the manifest resolves
  tools by name within the org and must not create tools.

## Order

```
Phase 1  first-run      A1 ─┬─ A2          (ships: one command → first chat)
                        A3 ─┴─ A4
Phase 2  agent-ci       B1 ─┬─ B2 ── B3 ─┐
                            └─ B4 ───────┴─ B5
Phase 3  improve-loop   C1 (B1,B3) ── C2 ;  C3 (B3)
         packs          D3, D4 (B4) ;  D1 (B4,B5) ── D2 (A4) ;  D5 (all)
```

Phase 1 is useful on its own (anyone can install and chat in minutes). Phase 2 makes suites meaningful
and is the core. Phase 3 features run in parallel.

---

## Feature A: `first-run`, one command to first chat (4 tasks)

Goal: `curl -fsSL …/install.sh | sh` (or `./scripts/install.sh`) → open the URL → register → chat, with no
hand-made secret and no separate model-ref step.

### A1. Published images + host-independent portal
- Portal: the browser calls a same-origin `/api/v1/*`; a Next route handler
  (`portal/src/app/api/v1/[...path]/route.ts`) forwards to `APEX_API_INTERNAL_URL` read at **runtime**
  (default `http://apex:8000`), streaming bodies through. `client.ts` defaults to the relative base;
  `NEXT_PUBLIC_API_URL` still wins when set (dev compose unchanged). `EmbedTokensCard` uses
  `window.location.origin` when no public URL is set.
- New workflow `.github/workflows/release.yml`: on push to `main` and on `v*` tags, build `apex/Dockerfile`
  and `portal/Dockerfile`, push `ghcr.io/anqahq/apex-api` and `ghcr.io/anqahq/apex-portal` with tags
  `main`, `sha-<short>`, and for tags `X.Y.Z` + `latest`. `permissions: packages: write` on that job only,
  `contents: read`; uses `GITHUB_TOKEN`, no new secret; pinned actions. Required checks unchanged.
- Tests: portal `npm run lint`, `npm run type-check`, `npm run build`; a unit test for the proxy's URL join
  and header pass-through if the portal has a test runner, otherwise say so.
- Model: Sonnet. **Hand review: CI workflow + new permission** (operator approved `packages: write`, Q6).

### A2. Release compose + install script
- `docker-compose.release.yml`: images from A1 (`${APEX_VERSION:-latest}`), no source mounts, portal prod
  image, one published port (portal, `${APEX_PORT:-3000}`), api/worker/postgres/redis/embeddings internal.
  Service `ollama` under profile `local` plus a one-shot `ollama-pull` service that pulls
  `${APEX_LOCAL_MODEL:-qwen2.5:3b}` and exits.
- `scripts/install.sh` (POSIX sh, idempotent: never overwrites an existing `.env`): checks docker + compose;
  generates `SECRET_KEY`, `POSTGRES_PASSWORD` (`openssl rand`) and a Fernet `APEX_ENCRYPTION_KEY`
  (32 random bytes, urlsafe base64, no Python needed); asks one question, "local model (Ollama, ~2 GB)
  or cloud key"; writes the `APEX_BOOTSTRAP_*` variables of A3 (for local also
  `APEX_ALLOW_PRIVATE_MODEL_URLS=true`, profile `local`); `compose pull && up -d`; waits for `/health`;
  prints the URL. `--non-interactive` with env vars for scripted installs. Secrets go to `.env` with mode
  600, never to stdout.
- README Quick start → the one command; the old manual path moves to `docs/deployment.md`.
- Tests: `shellcheck scripts/install.sh`; a bats-free smoke in `apex/tests/unit/scripts/` that runs the
  script with `--non-interactive --no-start` in a temp dir and checks `.env` keys (pattern as other script
  tests there); `docker compose -f docker-compose.release.yml config`.
- Model: Sonnet. **Hand review: deploy script + secret generation.** Parallel with A1 (image names fixed above).

### A3. Bootstrap model on first registration + one-step model setup
- Settings `APEX_BOOTSTRAP_PROVIDER`, `APEX_BOOTSTRAP_MODEL`, `APEX_BOOTSTRAP_BASE_URL`,
  `APEX_BOOTSTRAP_API_KEY` (optional). In `AuthService.register`, when the new org is the **first org on
  the server** and the provider is set: create a Connection (key encrypted as pasted keys are, never
  logged), a ModelRef, and a default judge config ("Groundedness & helpfulness", 1-5 rubric) on that
  model ref. Failure to bootstrap logs a warning and never blocks registration. The key is used once and
  not exposed through `APEX_SHARED_KEY_ENV_VARS`.
- `POST /connections` accepts an optional `default_model` and then creates the ModelRef in the same
  transaction, so the portal needs one step for "model".
- Tests: `tests/unit/services` (register bootstrap: first org only, second org untouched, bad config does not
  block), `tests/integration/api` connections with `default_model`; `poetry run mypy src/apex`;
  `poetry check --lock` if deps change.
- Model: Sonnet. **Hand review: credentials** (key handling). Parallel with A1/A2.

### A4. Portal first run
- After register (owner) and on `/home`, an org without agents goes to `/setup`.
- Wizard becomes: **1 Model** (shows the bootstrapped model and moves on, or one form: provider + key/URL +
  model → `POST /connections` with `default_model`), **2 Agent** (name + instructions, model preselected,
  knowledge optional), **3 Try it** (inline chat with the agent). Knowledge upload and team invite become
  optional cards after step 3, not locks.
- `/home` becomes a checklist + next steps: model ✓, agent ✓, first chat ✓, first test suite (link to
  evaluation), each with its link; shows the same for returning users.
- Tests: `npm run lint`, `npm run type-check`, `npm run build`; unit tests for the step-completion logic
  (pure function extracted from the wizard).
- Model: Sonnet. Depends: A3.

---

## Feature B: `agent-ci`, replay, gate, CLI, GitHub Action (5 tasks)

Goal: a suite run re-asks the agent (live, draft or a version) and judges the new answers; a check
compares draft against live and passes or fails; the same runs from a CLI and a GitHub Action against an
`apex.yaml` in the user's repo.

### B1. Drafts + versioning always on (migration)
- Remove `agent_versioning` from the optional feature set (`core/features.py`, `require_feature` on the
  three version routes, `/meta/features`, portal feature checks, `.env.example`, README, CLAUDE.md list,
  `test_feature_switches.py`).
- One Alembic migration: `agents.draft_config JSONB NULL`, `test_suites.run_on_change BOOLEAN NOT NULL
  DEFAULT false`, `evaluation_runs.target VARCHAR(32) NULL` (`saved` | `live` | `draft` | `version:N`),
  `evaluation_runs.agent_version_number INTEGER NULL`, `evaluation_scores.replayed_messages JSONB NULL`.
  Downgrade drops them. All later tasks use these columns; no other migration in this epic.
- `GET/PUT/DELETE /agents/{id}/draft` (Pydantic model = the snapshot shape; ids checked against the org),
  `POST /agents/{id}/draft/ship` (applies the draft via one `_apply_config` shared with `restore_version`,
  records a version with note, clears the draft; audit-logged).
- Tests: `tests/unit/services/test_agent_versioning.py` (extended), `tests/unit/test_feature_switches.py`,
  `tests/unit/test_migration_heads.py` (single head), integration draft/ship routes; mypy.
- Model: Sonnet. **Hand review: migration.**

### B2. Replay engine
- `services/replay_service.py`: for each saved conversation, take the user turns in order and run them
  through `ChatService` with a **config override** (live, draft or version config) under an ephemeral
  principal `replay:{run_id}:{item}`; the override builds a detached view and **never mutates the ORM
  agent** (no accidental flush). Store the new transcript in `evaluation_scores.replayed_messages` and
  judge it with the existing judge path.
- Side effects: in replay, API tools with a method other than GET return a stub result
  ("not called during replay"); RAG and read calls run. ChatEvents get `source="replay"`; the monitoring
  page excludes `replay` by default. Replay counts against the org quota.
- `POST /test-suites/{id}/run` gains `target` (default `live`; `saved` keeps today's re-judge behaviour);
  runs record `target` and `agent_version_number`.
- Tests: `tests/unit/services` (override overlay is pure and leaves the agent unchanged; write-tool stub),
  `tests/unit/services/test_evaluation_service.py`, integration replay run with the `mock` provider; mypy.
- Model: Sonnet. Depends: B1.

### B3. Checks (pass/fail gate) + run on change
- `POST /evaluation/test-suites/{id}/check {target: "draft" | "version:N", baseline_run_id?, max_drop: 0.3,
  min_score?, max_regressed_items?}`: starts the target replay run and, unless `baseline_run_id` is given,
  a `live` replay run of the same suite with the same judge (honest before/after, no stale baseline).
  `GET /evaluation/checks/{id}`: status, `passed`, overall before/after/delta, per-item delta with both
  answers, regressed items. Pure `evaluate_gate(rows, thresholds) -> GateResult`.
- Run on change: saving a draft starts checks for that agent's suites with `run_on_change`; a document
  upload/delete in a knowledge base an agent uses starts `live` runs of those suites. Debounced by job
  dedupe key (one per suite per 10 min). Webhook event `check.completed` when webhooks are on.
- Tests: unit for `evaluate_gate` (table-driven), `tests/unit/test_job_handlers.py`, integration check
  route with mock provider; mypy.
- Model: Sonnet. Depends: B2.

### B4. Agent manifest (`apex.yaml`)
- `apex/src/apex/manifest/`: Pydantic schema, version `1`:
  `agent {name, instructions, model (model-ref name, optional → org default), temperature, max_tokens,
  tools [names], knowledge [kb names], guardrails}`, `judge {name, rubric, prompt_template?}`,
  `suites [{name, run_on_change, cases [{name, turns [str], reference?}]}]`. JSON Schema exported to
  `docs/manifest.schema.json` by a test that fails when stale.
- `POST /manifest/apply {manifest, mode: "draft" | "ship" | "create"}`: resolves names in the org (unknown
  names → 422 listing them; never creates tools), upserts the agent, writes the draft (or ships), upserts
  the judge config and suites (cases → SavedConversations holding user turns only). `GET /agents/{id}/manifest`
  exports. Pure `manifest_to_config(manifest, lookup) -> config | errors`.
- A test validates every `packs/*/apex.yaml` against the schema (none yet; D3/D4 add packs).
- Tests: unit for schema + `manifest_to_config`, integration apply/export round trip; mypy.
- Model: Sonnet. Depends: B1. Parallel with B2/B3.

### B5. CLI + GitHub Action
- `cli/` package `apex-cli` (own `pyproject.toml`, httpx + typer, command `apex`), auth by `APEX_URL` +
  `APEX_API_KEY`: `apex push [dir]` (apply `apex.yaml` as draft; sync `knowledge/<kb>/` files by name +
  sha256 through the upload API), `apex test [--suite] [--max-drop] [--markdown FILE]` (check, table, exit
  1 on fail), `apex ship`, `apex export`.
- Composite action `actions/check/action.yml`: installs the CLI, `push`, `test --markdown`, posts or updates
  one PR comment with the diff (caller's `GITHUB_TOKEN`), fails on regression. Example workflow in
  `docs/ci.md`.
- CI: a `cli` job in `backend.yml` (ruff, mypy, pytest for `cli/`), not yet a required check.
- Known limit (documented): knowledge sync changes the live knowledge base; only prompt/config changes are
  isolated in the draft. Draft knowledge is out of scope.
- Tests: `cli/tests` with a mocked HTTP transport; `poetry check --lock` in `cli/`.
- Model: Sonnet. Depends: B3, B4. **Hand review: CI workflow change.**

---

## Feature C: `improve-loop`, weak spot → fix → test → ship (3 tasks)

### C1. Fix suggester
- `POST /evaluation/improvements {agent_id, score_ids}` (the items of one weak-spot cluster):
  `ImprovementService` loads the live config, the low-scoring transcripts, judge output and human comments,
  and asks the org's judge model (via `AgentRuntime` client, Pydantic-parsed output) for
  `FixSuggestion {diagnosis, kind: prompt | knowledge | both, instructions?, missing_topics [..], rationale}`.
  It writes `instructions` into the draft (never live), creates or updates a suite
  "Weak spot: <theme>" from the cluster's saved conversations, and starts checks on that suite and the
  agent's `run_on_change` suites. Missing knowledge is reported as topics to add, not invented content.
- Tests: unit with the mock runtime (parse, bad output → 502 with message, draft only), integration route; mypy.
- Model: Sonnet. Depends: B1, B3.

### C2. Portal: improve flow + drafts
- Weak spots page: "Suggest a fix" per cluster → panel with diagnosis, instructions diff (live vs draft),
  missing topics with a link to the knowledge base; edit the draft; "Test" shows the running checks.
- Agent edit page: "Save as draft" next to save; a banner when a draft exists (Test / Ship / Discard).
- Tests: `npm run lint`, `npm run type-check`, `npm run build`; unit tests for the diff helper.
- Model: Sonnet. Depends: C1.

### C3. Portal: before/after + ship
- `/evaluation/checks/[id]`: overall before/after, pass/fail with the thresholds, one row per conversation
  with old and new answer side by side and both scores, regressions first; "Ship draft" (confirm dialog
  when the check failed). Version history links each shipped version to its check.
- Tests: `npm run lint`, `npm run type-check`, `npm run build`.
- Model: Sonnet. Depends: B3. Parallel with C1/C2.

---

## Feature D: `packs`, ready-made verticals + your own (5 tasks)

A pack is a folder: `apex.yaml` (B4 manifest) + `knowledge/<kb-name>/<files>` + `README.md`. Data only:
no code, no tool definitions beyond names of tools that already exist in the org.

### D1. Pack installer
- `PackService.install(folder)`: creates the knowledge bases, uploads the documents through the knowledge
  service, applies the manifest in `create` mode (model → org default model ref when omitted).
  Built-in packs: `packs/` copied into the apex image; `GET /packs` (metadata from each `apex.yaml`),
  `POST /packs/{name}/install`, `POST /packs/install` (zip upload: size cap, file-count cap, no absolute
  paths or `..`, no symlinks, MIME allowlist as document upload).
- CLI: `apex pack install <folder | git-url>` (clones locally, zips, uploads).
- Tests: unit for zip validation (traversal, bomb, symlink), integration install of a fixture pack; mypy;
  `cli/tests`.
- Model: Sonnet. Depends: B4, B5. Security-sensitive (zip handling): covered by the feature's hand review.

### D2. Portal: start from a pack
- "Start from a pack" on `/setup` (after step 1) and on the new-agent page: built-in packs with
  description, install with progress (embedding status), then the agent page with "Run the test suite".
  "Import pack (.zip)".
- Tests: `npm run lint`, `npm run type-check`, `npm run build`.
- Model: Sonnet. Depends: D1, A4.

### D3. HR policy assistant pack
- `packs/hr-policy-assistant/`: instructions (answer only from policy, cite the document, send to HR when not
  covered), judge rubric (grounded, cites, admits gaps, tone), knowledge from
  `examples/sample-knowledge-base` (Brightfield, fictional) expanded to 5-6 documents, 12-15 cases
  including out-of-scope and ambiguous questions.
- Tests: the B4 pack-schema test.
- Model: Sonnet. Depends: B4. Parallel with D4.

### D4. IT helpdesk pack
- `packs/it-helpdesk/`: fictional company docs (password reset, VPN, devices, software requests, incident
  escalation), instructions, rubric, 12-15 cases.
- Tests: the B4 pack-schema test.
- Model: Sonnet. Depends: B4. Parallel with D3.

### D5. Docs + positioning
- README: positioning line, who it is for, one-command quick start, "the quality loop in 5 minutes" with
  the HR pack. `docs/packs.md` (format reference, write your own), `docs/ci.md` (Action usage), update
  `docs/PROJECT_STATE.md` (rows: replay, checks, CLI/Action, improve loop, packs; versioning now core).
- Docs only.
- Model: Sonnet. Depends: all other tasks.

---

## Task breakdown

| Task | Feature | Model | Depends | Hand review |
|---|---|---|---|---|
| A1 Published images + host-independent portal | first-run | Sonnet | — | **CI workflow + `packages: write`** |
| A2 Release compose + install script | first-run | Sonnet | — (names fixed in A1) | **deploy script, secret generation** |
| A3 Bootstrap model + one-step model setup | first-run | Sonnet | — | **credentials** |
| A4 Portal first run | first-run | Sonnet | A3 | — |
| B1 Drafts + versioning always on | agent-ci | Sonnet | — | **migration** |
| B2 Replay engine | agent-ci | Sonnet | B1 | — |
| B3 Checks + run on change | agent-ci | Sonnet | B2 | — |
| B4 Agent manifest | agent-ci | Sonnet | B1 | — |
| B5 CLI + GitHub Action | agent-ci | Sonnet | B3, B4 | **CI workflow** |
| C1 Fix suggester | improve-loop | Sonnet | B1, B3 | — |
| C2 Portal improve flow + drafts | improve-loop | Sonnet | C1 | — |
| C3 Portal before/after + ship | improve-loop | Sonnet | B3 | — |
| D1 Pack installer | packs | Sonnet | B4, B5 | zip handling (in feature review) |
| D2 Portal start from a pack | packs | Sonnet | D1, A4 | — |
| D3 HR policy pack | packs | Sonnet | B4 | — |
| D4 IT helpdesk pack | packs | Sonnet | B4 | — |
| D5 Docs + positioning | packs | Sonnet | all | — (docs) |

Per RULES: hand review once per feature over `git diff origin/main...origin/feature/<name>`, covering the
parts in bold. Every backend task runs `poetry run pytest` for the touched test folders plus
`poetry run mypy src/apex`; B1 also `tests/unit/test_migration_heads.py`; any dependency change runs
`poetry check --lock`. Portal tasks run lint, type-check and build. Postgres-only suites stay in CI.

## Known limits and risks

- **Judge and model variance:** replay with temperature > 0 and an LLM judge are noisy; a single-run delta
  of a few tenths can be noise. Default `max_drop` 0.3 on a 1-5 scale; B3 reports per-item deltas so a
  person can judge. Repeated runs per item are a later option, not in scope.
- **Small local models** (3B on CPU) are slow and weak judges; the installer says so and the cloud-key
  path stays one question away.
- **Cost:** a check costs (turns × items) agent calls plus judge calls, twice (live and draft). It counts
  against quota and shows in monitoring under `replay`.
- **Knowledge is not drafted:** knowledge changes apply live; checks after upload show the effect, they do
  not stop it (B5 limit).
- **AGPL:** kept (2026-12-26 decision); packs are data, so pack authors choose their own licence for them.
