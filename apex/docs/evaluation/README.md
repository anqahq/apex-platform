# Evaluation Module

LLM-as-judge scoring for agent responses: create evaluation runs, process them via a worker, persist scores, track trends over time, and run regression tests via test suites.

---

## Judge configuration

Evaluation requires **explicit judge configuration** per run — no defaults. The platform does not assume a judge model or provider.

When creating a run (`POST /evaluation/runs`), provide **one** of:

- **`judge_config_id`**: Reference to a stored `EvaluationJudgeConfig` (name, prompt template, rubric, model ref). Config is snapshotted at run creation so changes don't affect past runs.
- **`inline_judge_config`**: Inline config with **`model_ref_id` required**. Optional `prompt_template` and `rubric` override defaults.

Missing config → `400: "Must provide judge_config_id or inline_judge_config"`.  
Inline config without `model_ref_id` → `400: "inline_judge_config must include model_ref_id"`.

### API keys

The judge model is resolved via `model_ref` → `connection` → `provider` + `api_key_env_var`. Set the relevant env var:

```
OPENAI_API_KEY=sk-...
ANTHROPIC_API_KEY=...
GROQ_API_KEY=...
```

Both the **apex** and **apex-eval-worker** containers receive these vars. There are no `JUDGE_MODEL` / `JUDGE_PROVIDER` defaults.

---

## Batch & parallel execution

The worker processes each item in a run concurrently:

- `asyncio.gather` + `asyncio.Semaphore(_JUDGE_CONCURRENCY=10)` limits concurrent judge calls per run.
- Batch item resolution (`get_scope_items`) is also parallelized via `asyncio.gather`.
- A single `httpx.AsyncClient` is created once per run and passed through to avoid connection overhead.

---

## Score trends

`GET /evaluation/trends?days=N` aggregates completed run scores by (date, agent_id).

Portal: **Trends tab** — Recharts line chart with one line per agent, 7/30/90-day selector.

---

## Test suites & regression testing

A `TestSuite` groups a set of saved conversations under a name and agent. Use it to run the same conversations against a new model or prompt and compare scores.

```
POST   /evaluation/test-suites                      create suite
GET    /evaluation/test-suites                      list suites
GET    /evaluation/test-suites/{id}                 get suite
PUT    /evaluation/test-suites/{id}                 update suite
DELETE /evaluation/test-suites/{id}                 delete suite
POST   /evaluation/test-suites/{id}/run             trigger batch eval run for this suite
GET    /evaluation/test-suites/{id}/runs            list runs for this suite
GET    /evaluation/test-suites/{id}/compare         compare two runs (delta per conversation)
  ?new_run_id=<uuid>&baseline_run_id=<uuid>
```

Portal: **Suites tab** — create/run/compare UI with per-conversation delta table (▲/▼ with color).

---

## What's not built yet

- **Weak spot clustering** — group low-scoring conversations by embedding similarity or tool used to surface systematic failure patterns. Needs data volume to be meaningful.
- **Retrieval evaluation** — score retrieval separately from generation (recall@k against known question-document pairs).
