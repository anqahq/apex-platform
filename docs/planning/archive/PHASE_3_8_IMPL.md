# Phase 3.8 — Implementation Plan (Fine-tuning data export)

**Spec:** `docs/planning/phases/PHASE_3_ENTERPRISE.md §3.8`
**Format:** AI-agent executor plan. Dense, concrete. No prose.
**Stubs already in tree (fill, don't duplicate):** `apex/src/apex/models/fine_tuning.py`,
`apex/src/apex/services/fine_tuning_service.py`, `apex/src/apex/api/v1/routes/fine_tuning.py`
(all 1-line). FE `portal/src/lib/api/fine-tuning.ts` exists but points at nonexistent
`/fine-tuning` CRUD — **replace its body** with the export client.

---

## Goal
Stream labeled (judge + human scored) conversations as downloadable fine-tuning datasets
(OpenAI JSONL / Anthropic / CSV), org-scoped + enterprise-gated, via a chunked endpoint that
never buffers the full dataset — so enterprise customers can export training data filtered by
agent, date, and score floor.

## Ground-truth schema facts (verified — do not re-derive)
- `EvaluationScore` (`apex/src/apex/models/evaluation.py:149`): `run_id` FK, `scores: dict`
  (judge sub-scores, e.g. `{"accuracy":4,"tone":5}` — **there is NO `judge_score` column**),
  `human_score: float | None`, `saved_conversation_id: UUID | None` FK → `saved_conversations.id`.
- **Judge score = mean of numeric values in `EvaluationScore.scores`** (mirror existing
  `EvaluationScoreRepository.get_low_scores_with_conversations` at line 387). Compute in Python.
- `SavedConversation` (`evaluation.py:16`): `messages: list[dict] | None` (role/content snapshot),
  `organization_id`, `agent_id`, `label`, `created_at`.
- Org scoping path: `EvaluationScore` → join `EvaluationRun` (`organization_id`) → join
  `SavedConversation` on `EvaluationScore.saved_conversation_id`.
- `min_human_score` → SQL filter (`human_score >= x AND human_score IS NOT NULL`).
  `min_judge_score` → Python filter on computed mean (cannot filter JSON dict mean in SQL).
- Date filter → `EvaluationRun.created_at` (score recency), consistent with eval repo filters.
- `require_enterprise` (`api/dependencies.py:43`): zero-arg dependency, raises 403 when
  `settings.is_enterprise` false.
- `get_current_principal` (`api/dependencies.py:131`) → `dict` with `principal["org_id"]: str`.
- DI pattern in routes: `db: AsyncSession = Depends(get_db)`, construct repos inline from `db`.
- No new DB model needed — read-only projection. `models/fine_tuning.py` stays minimal.

---

## Execution groups

### Group 1 — Backend data + serialization core [PARALLEL]
1. `apex/src/apex/repositories/evaluation_repository.py` — EDIT — add async-streaming method to
   `EvaluationScoreRepository` (class at line 253). Signature:
   ```python
   async def iter_scored_conversations(
       self,
       org_id: UUID,
       agent_id: UUID | None = None,
       date_from: datetime | None = None,
       date_to: datetime | None = None,
       min_human: float | None = None,
   ) -> AsyncIterator[tuple[SavedConversation, EvaluationScore]]:
   ```
   Build `select(SavedConversation, EvaluationScore).join(EvaluationRun, EvaluationScore.run_id ==
   EvaluationRun.id).join(SavedConversation, EvaluationScore.saved_conversation_id ==
   SavedConversation.id).where(EvaluationRun.organization_id == org_id,
   EvaluationScore.saved_conversation_id.isnot(None))`. Conditionally add
   `EvaluationRun.agent_id == agent_id`, `EvaluationRun.created_at >= date_from`,
   `EvaluationRun.created_at <= date_to`, `EvaluationScore.human_score >= min_human` (+
   `human_score.isnot(None)`). `.order_by(EvaluationRun.created_at.desc())`. Stream:
   `result = await self.session.stream(stmt.execution_options(yield_per=200))` then
   `async for conv, score in result: yield conv, score`. Add `from typing import AsyncIterator`,
   `from sqlalchemy import ...` (existing `select` import OK).
2. `apex/src/apex/services/fine_tuning_service.py` — CREATE (fill stub) — schemas + serializers +
   service. Define `ExportFormat`, `ExportRequest` (see New types). Module-level helpers:
   - `_judge_mean(scores: dict) -> float | None`: mean of numeric values, None if none.
   - Serializers `(row: dict) -> bytes`: `_ser_openai`, `_ser_anthropic`, `_ser_csv_row`.
   - `_SERIALIZERS: dict[ExportFormat, Callable]`, `_MEDIA: dict[ExportFormat, tuple[str,str]]`
     → `openai_jsonl`→`("application/x-ndjson","jsonl")`, `anthropic`→`("application/x-ndjson","jsonl")`,
     `csv`→`("text/csv","csv")`.
   - Class `FineTuningExportService` (see New types) with `iter_rows`, `stream`.
3. `apex/src/apex/models/fine_tuning.py` — EDIT — leave as docstring-only placeholder (no model).
   Add one-line comment: `# No ORM model — fine-tuning export is a read-only projection (Phase 3.8).`

### Group 2 — Endpoint wiring (requires: Group 1) [SEQUENTIAL]
4. `apex/src/apex/api/v1/routes/fine_tuning.py` — CREATE (fill stub) — router + endpoint
   (see New types / endpoint block). `prefix="/evaluation"`, `tags=["fine-tuning"]`,
   `dependencies=[Depends(require_enterprise)]`. Endpoint `POST /export`.
5. `apex/src/apex/api/main.py` — EDIT — register router. Add `fine_tuning` to the
   `from apex.api.v1.routes import ...` line (line 27) and
   `app.include_router(fine_tuning.router, prefix="/api/v1")` after the evaluation include (line 347).

### Group 3 — Frontend (requires: Group 2) [PARALLEL]
6. `portal/src/lib/api/fine-tuning.ts` — EDIT — **replace entire body**. Export a blob-download
   client (see FE block) hitting `POST /api/v1/evaluation/export`, reading response as blob,
   triggering browser download with filename from `Content-Disposition` (fallback `export.{ext}`).
7. `portal/src/app/(dashboard)/evaluation/page.tsx` — EDIT — add an "Export" button + filter
   popover in the page header (near the existing `RefreshCw`/`Plus` controls). Fields: agent
   (optional), date_from, date_to, min_human_score, min_judge_score, format select. On submit call
   the FE export client. Keep it a small client component; reuse existing shadcn `Button`,
   `Label`, `Card`. New component file `portal/src/components/evaluation/ExportPanel.tsx` is
   acceptable rather than inlining.

### Group 4 — Tests (requires: Groups 1–2; alongside 3) [PARALLEL]
8. `apex/tests/unit/services/test_fine_tuning_export.py` — CREATE — serializer + filter units.
9. `apex/tests/integration/api/test_fine_tuning_export.py` — CREATE — endpoint, org isolation, gating.

### Group 5 — Docs (requires: all) [SEQUENTIAL]
10. `docs/PROJECT_STATE.md` — EDIT — mark Phase 3.8 ✅ with one-line summary.
11. `docs/DECISIONS.md` — EDIT — append entry (required by commit-msg hook; same commit).

---

## New types / exceptions / constants

In `apex/src/apex/services/fine_tuning_service.py`:
```python
from __future__ import annotations
import csv, io, json
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from enum import Enum
from uuid import UUID
from pydantic import BaseModel

class ExportFormat(str, Enum):
    openai_jsonl = "openai_jsonl"
    anthropic = "anthropic"
    csv = "csv"

class ExportRequest(BaseModel):
    agent_id: UUID | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None
    min_human_score: float | None = None
    min_judge_score: float | None = None
    format: ExportFormat = ExportFormat.openai_jsonl

class FineTuningExportService:
    def __init__(self, eval_score_repo: "EvaluationScoreRepository"):
        self._scores = eval_score_repo

    async def iter_rows(self, org_id: UUID, req: ExportRequest) -> AsyncIterator[dict]:
        async for conv, score in self._scores.iter_scored_conversations(
            org_id, agent_id=req.agent_id, date_from=req.date_from,
            date_to=req.date_to, min_human=req.min_human_score,
        ):
            if not conv.messages:
                continue
            judge = _judge_mean(score.scores or {})
            if req.min_judge_score is not None and (judge is None or judge < req.min_judge_score):
                continue
            yield {
                "conversation_id": str(conv.id),
                "messages": conv.messages,
                "human_score": score.human_score,
                "judge_score": judge,
                "label": conv.label,
            }

    async def stream(self, org_id: UUID, req: ExportRequest) -> AsyncIterator[bytes]:
        serialize = _SERIALIZERS[req.format]
        if req.format is ExportFormat.csv:
            yield _CSV_HEADER
        async for row in self.iter_rows(org_id, req):
            yield serialize(row)
```

Serializer contracts:
- `_judge_mean(scores)`: `vals=[v for v in scores.values() if isinstance(v,(int,float))]; return sum(vals)/len(vals) if vals else None`.
- `_ser_openai(row)`: `(json.dumps({"messages": row["messages"]}) + "\n").encode()`.
- `_ser_anthropic(row)`: map to current Anthropic fine-tuning shape — **verify spec at build**;
  default `(json.dumps({"messages": row["messages"]}) + "\n").encode()` (separate leading `system`
  message if Anthropic requires it).
- `_ser_csv_row(row)`: write one CSV row to `io.StringIO` via `csv.writer`, columns
  `[conversation_id, messages_joined, human_score, judge_score, label]` where
  `messages_joined = " ".join(f'{m.get("role")}: {m.get("content")}' for m in row["messages"])`;
  return `buf.getvalue().encode()`.
- `_CSV_HEADER: bytes = b"conversation_id,messages_joined,human_score,judge_score,label\r\n"`.

In `apex/src/apex/api/v1/routes/fine_tuning.py`:
```python
from __future__ import annotations
from uuid import UUID
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from apex.api.dependencies import get_current_principal, require_enterprise
from apex.core.database import get_db
from apex.repositories.evaluation_repository import EvaluationScoreRepository
from apex.services.fine_tuning_service import ExportRequest, FineTuningExportService, _MEDIA

router = APIRouter(prefix="/evaluation", tags=["fine-tuning"],
                   dependencies=[Depends(require_enterprise)])

@router.post("/export")
async def export_fine_tuning(
    req: ExportRequest,
    principal: dict = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    svc = FineTuningExportService(EvaluationScoreRepository(db))
    media, ext = _MEDIA[req.format]
    return StreamingResponse(
        svc.stream(UUID(principal["org_id"]), req),
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="fine-tuning-export.{ext}"'},
    )
```

## Insertion points for large file edits
- `apex/src/apex/api/main.py` (402 lines): (a) line 27 import — append `fine_tuning` to the
  `from apex.api.v1.routes import agents, auth, chat, ...` tuple. (b) AFTER line 347
  `app.include_router(evaluation.router, prefix="/api/v1")` insert
  `app.include_router(fine_tuning.router, prefix="/api/v1")`.
- `apex/src/apex/repositories/evaluation_repository.py` (483 lines): insert `iter_scored_conversations`
  AFTER `get_low_scores_with_conversations` (ends line 430), before the `@dataclass LowScoreRow`
  (line 433) — i.e. as the last method of `EvaluationScoreRepository`. Add `AsyncIterator` import.
- `portal/src/app/(dashboard)/evaluation/page.tsx` (large): insert `<ExportPanel />` (or button)
  in the header control row that currently holds the refresh/create buttons; import at top.

## FE export client (`portal/src/lib/api/fine-tuning.ts`, full replacement)
```ts
import { apiClient } from "./client"

export interface ExportRequest {
  agent_id?: string | null
  date_from?: string | null
  date_to?: string | null
  min_human_score?: number | null
  min_judge_score?: number | null
  format: "openai_jsonl" | "anthropic" | "csv"
}

export const fineTuningApi = {
  export: async (req: ExportRequest) => {
    const res = await apiClient.post("/evaluation/export", req, { responseType: "blob" })
    const cd: string = res.headers["content-disposition"] || ""
    const match = cd.match(/filename="?([^"]+)"?/)
    const ext = req.format === "csv" ? "csv" : "jsonl"
    const filename = match?.[1] ?? `fine-tuning-export.${ext}`
    const url = window.URL.createObjectURL(res.data as Blob)
    const a = document.createElement("a")
    a.href = url; a.download = filename; a.click()
    window.URL.revokeObjectURL(url)
  },
}
```
(`apiClient` is the shared axios instance in `portal/src/lib/api/client.ts`.)

## Test cases (one line each)
- `test_fine_tuning_export.py::test_openai_serializer_emits_valid_jsonl_line` — [UNIT] `_ser_openai` output parses as JSON with `messages` key, ends `\n`.
- `test_fine_tuning_export.py::test_csv_header_and_row_escaping` — [UNIT] header is the 5-column line; commas/quotes in content are CSV-escaped.
- `test_fine_tuning_export.py::test_anthropic_serializer_shape` — [UNIT] anthropic line parses to expected message shape.
- `test_fine_tuning_export.py::test_judge_mean_ignores_nonnumeric_and_handles_empty` — [UNIT] mean over numeric values only; None when empty.
- `test_fine_tuning_export.py::test_iter_rows_excludes_below_min_judge_score` — [UNIT] row with judge mean < `min_judge_score` filtered out (mock repo).
- `test_fine_tuning_export.py::test_iter_rows_skips_empty_messages` — [UNIT] conv with `messages=None` skipped.
- `test_fine_tuning_export.py::test_csv_format_yields_header_first` — [UNIT] first `stream()` chunk for csv is `_CSV_HEADER`.
- `test_fine_tuning_export.py::test_export_request_defaults_to_openai_jsonl` — [UNIT] `ExportRequest().format == openai_jsonl`.
- `test_fine_tuning_export.py::test_export_jsonl_for_seeded_scored_conversations` — [INTEGRATION] seeded scored convs export as parseable JSONL lines.
- `test_fine_tuning_export.py::test_export_sets_content_disposition_attachment` — [INTEGRATION] response header `Content-Disposition` filename matches format ext.
- `test_fine_tuning_export.py::test_export_org_isolation` — [INTEGRATION] org A export excludes org B's scored conversations.
- `test_fine_tuning_export.py::test_export_min_human_score_filter` — [INTEGRATION] rows with `human_score` below floor excluded.
- `test_fine_tuning_export.py::test_export_403_in_community_edition` — [INTEGRATION] `settings.is_enterprise=False` → 403.

## Completion signal
- `POST /api/v1/evaluation/export` returns 200 streaming `application/x-ndjson` (jsonl/anthropic) or `text/csv` with `Content-Disposition: attachment`.
- Response body is one JSON object per line (`{"messages":[...]}`) for openai_jsonl; CSV starts with the 5-column header.
- Rows filtered by `agent_id`, `date_from`/`date_to` (on run created_at), `min_human_score` (SQL), `min_judge_score` (computed mean) — out-of-range rows absent.
- Query streams via `session.stream(...).execution_options(yield_per=200)` — no full-dataset list materialized in service or repo.
- Org A's export contains zero rows belonging to org B.
- `settings.is_enterprise=False` → endpoint returns 403.
- Community edition: `fine_tuning.router` registered; gate returns 403 not 404.
- Portal evaluation page shows an Export button that downloads a file with the selected format/filters.
- `docs/PROJECT_STATE.md` Phase 3.8 = ✅; `docs/DECISIONS.md` has the new entry.

## Constraints
- No comments unless WHY is non-obvious.
- No error handling for internal/impossible paths (let global handlers in `main.py` catch).
- No new ORM model / migration — read-only projection only.
- No backwards-compat shims; the old `/fine-tuning` CRUD FE methods are dead — replace, don't keep.
- Streaming only — never build a full list of rows/bytes.
- `docs/DECISIONS.md` entry required in the same commit (commit-msg hook blocks otherwise):
  *what* (streaming export endpoint, 3 formats) + *why* (large datasets, no buffering; reuse eval
  data) + *alternative rejected* (buffered response / async job model / new export table).

## Files touched — quick reference
| File | Action |
|------|--------|
| `apex/src/apex/repositories/evaluation_repository.py` | EDIT — `iter_scored_conversations` streaming join |
| `apex/src/apex/services/fine_tuning_service.py` | CREATE (fill stub) — schemas, serializers, service |
| `apex/src/apex/api/v1/routes/fine_tuning.py` | CREATE (fill stub) — `POST /evaluation/export` |
| `apex/src/apex/api/main.py` | EDIT — import + register router |
| `apex/src/apex/models/fine_tuning.py` | EDIT — keep placeholder, note no-model |
| `portal/src/lib/api/fine-tuning.ts` | EDIT — replace body with export blob client |
| `portal/src/app/(dashboard)/evaluation/page.tsx` | EDIT — export button + filters |
| `portal/src/components/evaluation/ExportPanel.tsx` | CREATE (optional) — export UI |
| `apex/tests/unit/services/test_fine_tuning_export.py` | CREATE |
| `apex/tests/integration/api/test_fine_tuning_export.py` | CREATE |
| `docs/PROJECT_STATE.md`, `docs/DECISIONS.md` | EDIT — status + decision |
