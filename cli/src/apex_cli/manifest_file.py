"""Read `apex.yaml` from a directory."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from apex_cli.client import ApexError

MANIFEST_NAME = "apex.yaml"


def load_manifest(directory: Path) -> dict[str, Any]:
    path = directory / MANIFEST_NAME
    if not path.is_file():
        raise ApexError(f"{path} not found")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ApexError(f"{path}: invalid YAML: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("agent"), dict) or not data["agent"].get("name"):
        raise ApexError(f"{path}: needs an `agent` with a `name`")
    return data


def agent_name(manifest: dict[str, Any]) -> str:
    return str(manifest["agent"]["name"])


def suite_names(manifest: dict[str, Any]) -> list[str]:
    return [str(s["name"]) for s in manifest.get("suites") or [] if isinstance(s, dict) and "name" in s]
