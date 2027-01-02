"""Schema of apex.yaml: validation, the exported JSON Schema and the packs."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from apex.manifest import Manifest

REPO_ROOT = Path(__file__).resolve().parents[4]
SCHEMA_FILE = REPO_ROOT / "docs" / "manifest.schema.json"

MINIMAL = {"version": 1, "agent": {"name": "support"}}


def _with(**changes):
    return {**MINIMAL, **changes}


def test_minimal_manifest_is_valid():
    manifest = Manifest.model_validate(MINIMAL)
    assert manifest.agent.tools is None
    assert manifest.suites == []


def test_full_manifest_is_valid():
    manifest = Manifest.model_validate(
        {
            "version": 1,
            "agent": {
                "name": "hr",
                "instructions": "Be brief.",
                "model": "gpt",
                "temperature": 0.2,
                "max_tokens": 500,
                "tools": ["lookup"],
                "knowledge": ["policies"],
                "guardrails": {"max_input_chars": 2000},
            },
            "judge": {"name": "quality", "rubric": {"accuracy": "1-5"}},
            "suites": [
                {
                    "name": "smoke",
                    "run_on_change": True,
                    "cases": [{"name": "leave", "turns": ["How many days?"], "reference": "25"}],
                }
            ],
        }
    )
    assert manifest.suites[0].cases[0].reference == "25"


@pytest.mark.parametrize(
    "data",
    [
        _with(version=2),
        {"agent": {"name": "a"}},
        {"version": 1},
        _with(unknown=1),
        {"version": 1, "agent": {"name": "a", "tols": []}},
        {"version": 1, "agent": {"name": "a", "temperature": 3}},
        {"version": 1, "agent": {"name": "a", "tools": ["x", "x"]}},
        _with(suites=[{"name": "s", "cases": [{"name": "c", "turns": []}]}]),
        _with(suites=[{"name": "s"}, {"name": "s"}]),
        _with(
            suites=[
                {"name": "s", "cases": [{"name": "c", "turns": ["a"]}, {"name": "c", "turns": ["b"]}]}
            ]
        ),
    ],
)
def test_invalid_manifests_are_rejected(data):
    with pytest.raises(ValidationError):
        Manifest.model_validate(data)


def test_json_schema_file_is_current():
    expected = Manifest.model_json_schema()
    if os.environ.get("APEX_UPDATE_SCHEMA"):
        SCHEMA_FILE.write_text(json.dumps(expected, indent=2) + "\n")
    actual = json.loads(SCHEMA_FILE.read_text())
    assert actual == expected, (
        "docs/manifest.schema.json is stale; regenerate it with "
        "APEX_UPDATE_SCHEMA=1 pytest tests/unit/manifest. Expected:\n"
        + json.dumps(expected, indent=2)
    )


def test_every_pack_manifest_is_valid():
    yaml = pytest.importorskip("yaml")
    for path in sorted((REPO_ROOT / "packs").glob("*/apex.yaml")):
        Manifest.model_validate(yaml.safe_load(path.read_text()))
