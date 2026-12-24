"""Fine-tuning orchestration service."""

from __future__ import annotations

import csv
import io
import json
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from enum import Enum
from typing import TYPE_CHECKING
from uuid import UUID

from pydantic import BaseModel

if TYPE_CHECKING:
    from apex.repositories.evaluation_repository import EvaluationScoreRepository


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


def _judge_mean(scores: dict) -> float | None:
    vals = [v for v in scores.values() if isinstance(v, (int, float))]
    return sum(vals) / len(vals) if vals else None


def _ser_openai(row: dict) -> bytes:
    return (json.dumps({"messages": row["messages"]}) + "\n").encode()


def _ser_anthropic(row: dict) -> bytes:
    messages = row["messages"]
    system = None
    turns = []
    for m in messages:
        if m.get("role") == "system":
            system = m.get("content", "")
        else:
            turns.append({"role": m.get("role"), "content": m.get("content")})
    obj: dict = {"messages": turns}
    if system:
        obj["system"] = system
    return (json.dumps(obj) + "\n").encode()


def _ser_csv_row(row: dict) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    messages_joined = " ".join(
        f'{m.get("role")}: {m.get("content")}' for m in row["messages"]
    )
    writer.writerow([
        row["conversation_id"],
        messages_joined,
        row["human_score"],
        row["judge_score"],
        row["label"],
    ])
    return buf.getvalue().encode()


_CSV_HEADER: bytes = b"conversation_id,messages_joined,human_score,judge_score,label\r\n"

_SERIALIZERS: dict[ExportFormat, Callable[[dict], bytes]] = {
    ExportFormat.openai_jsonl: _ser_openai,
    ExportFormat.anthropic: _ser_anthropic,
    ExportFormat.csv: _ser_csv_row,
}

_MEDIA: dict[ExportFormat, tuple[str, str]] = {
    ExportFormat.openai_jsonl: ("application/x-ndjson", "jsonl"),
    ExportFormat.anthropic: ("application/x-ndjson", "jsonl"),
    ExportFormat.csv: ("text/csv", "csv"),
}


class FineTuningExportService:
    def __init__(self, eval_score_repo: "EvaluationScoreRepository"): 
        self._scores = eval_score_repo

    async def iter_rows(self, org_id: UUID, req: ExportRequest) -> AsyncIterator[dict]:
        async for conv, score in self._scores.iter_scored_conversations(
            org_id,
            agent_id=req.agent_id,
            date_from=req.date_from,
            date_to=req.date_to,
            min_human=req.min_human_score,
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
