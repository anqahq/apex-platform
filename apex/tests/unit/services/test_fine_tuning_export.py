"""Unit tests for fine-tuning export service."""

from __future__ import annotations

import csv
import io
import json
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest

from apex.services.fine_tuning_service import (
    ExportFormat,
    ExportRequest,
    FineTuningExportService,
    _CSV_HEADER,
    _judge_mean,
    _ser_anthropic,
    _ser_csv_row,
    _ser_openai,
)


def _make_row(**kwargs) -> dict:
    defaults = {
        "conversation_id": str(uuid4()),
        "messages": [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi there"},
        ],
        "human_score": 4.0,
        "judge_score": 3.5,
        "label": "test",
    }
    return {**defaults, **kwargs}


def test_export_request_defaults_to_openai_jsonl():
    assert ExportRequest().format == ExportFormat.openai_jsonl


def test_judge_mean_ignores_nonnumeric_and_handles_empty():
    assert _judge_mean({"accuracy": 4, "tone": 5}) == pytest.approx(4.5)
    assert _judge_mean({"note": "good", "accuracy": 3}) == pytest.approx(3.0)
    assert _judge_mean({}) is None
    assert _judge_mean({"note": "good"}) is None


def test_openai_serializer_emits_valid_jsonl_line():
    row = _make_row()
    out = _ser_openai(row)
    assert out.endswith(b"\n")
    parsed = json.loads(out.decode())
    assert "messages" in parsed
    assert parsed["messages"] == row["messages"]


def test_anthropic_serializer_shape():
    row = _make_row(
        messages=[
            {"role": "system", "content": "You are helpful"},
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi"},
        ]
    )
    out = _ser_anthropic(row)
    parsed = json.loads(out.decode())
    assert parsed["system"] == "You are helpful"
    assert all(m["role"] != "system" for m in parsed["messages"])
    assert len(parsed["messages"]) == 2


def test_anthropic_serializer_no_system():
    row = _make_row()
    out = _ser_anthropic(row)
    parsed = json.loads(out.decode())
    assert "system" not in parsed
    assert len(parsed["messages"]) == 2


def test_csv_header_and_row_escaping():
    row = _make_row(
        messages=[{"role": "user", "content": 'say "hello, world"'}],
        human_score=3.0,
        judge_score=4.0,
        label="my label",
    )
    out = _ser_csv_row(row)
    reader = csv.reader(io.StringIO(out.decode()))
    cells = next(reader)
    assert len(cells) == 5
    assert 'say "hello, world"' in cells[1]
    assert cells[2] == "3.0"
    assert cells[3] == "4.0"
    assert cells[4] == "my label"


def test_csv_format_yields_header_first():
    async def _run():
        class FakeRepo:
            async def iter_scored_conversations(self, *args, **kwargs) -> AsyncIterator:
                return
                yield  # make it an async generator

        svc = FineTuningExportService(FakeRepo())
        chunks = []
        async for chunk in svc.stream(uuid4(), ExportRequest(format=ExportFormat.csv)):
            chunks.append(chunk)
        return chunks

    import asyncio
    chunks = asyncio.get_event_loop().run_until_complete(_run())
    assert chunks[0] == _CSV_HEADER


def test_iter_rows_skips_empty_messages():
    async def _run():
        from unittest.mock import AsyncMock, MagicMock

        conv = MagicMock()
        conv.messages = None
        score = MagicMock()
        score.scores = {"accuracy": 4}

        async def _iter(*args, **kwargs):
            yield conv, score

        repo = MagicMock()
        repo.iter_scored_conversations = _iter
        svc = FineTuningExportService(repo)
        rows = [r async for r in svc.iter_rows(uuid4(), ExportRequest())]
        return rows

    import asyncio
    rows = asyncio.get_event_loop().run_until_complete(_run())
    assert rows == []


def test_iter_rows_excludes_below_min_judge_score():
    async def _run():
        from unittest.mock import MagicMock

        conv = MagicMock()
        conv.messages = [{"role": "user", "content": "hi"}]
        conv.id = uuid4()
        conv.label = "x"
        score = MagicMock()
        score.scores = {"accuracy": 2}  # mean = 2.0, below threshold 3.0
        score.human_score = 4.0

        async def _iter(*args, **kwargs):
            yield conv, score

        repo = MagicMock()
        repo.iter_scored_conversations = _iter
        svc = FineTuningExportService(repo)
        rows = [r async for r in svc.iter_rows(uuid4(), ExportRequest(min_judge_score=3.0))]
        return rows

    import asyncio
    rows = asyncio.get_event_loop().run_until_complete(_run())
    assert rows == []
