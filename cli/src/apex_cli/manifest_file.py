"""Read `apex.yaml` from a directory."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from apex_cli.client import ApexError

MANIFEST_NAME = "apex.yaml"


def load_manifest(directory: Path) -> dict[str, Any]:
    path = directory / MANIFEST_NAME
    if path.is_symlink() or (path.exists() and not path.resolve().is_relative_to(directory.resolve())):
        raise ApexError(f"{path} is a symlink; symlinks are not followed")
    if not path.is_file():
        raise ApexError(f"{path} not found")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError as exc:
        raise ApexError(f"{path}: not valid UTF-8") from exc
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" at line {mark.line + 1}" if mark is not None else ""
        raise ApexError(f"{path}: invalid YAML{where}") from None
    if not isinstance(data, dict) or not isinstance(data.get("agent"), dict) or not data["agent"].get("name"):
        raise ApexError(f"{path}: needs an `agent` with a `name`")
    return data


def agent_name(manifest: dict[str, Any]) -> str:
    return str(manifest["agent"]["name"])


def judge_name(manifest: dict[str, Any]) -> str | None:
    judge = manifest.get("judge")
    return str(judge["name"]) if isinstance(judge, dict) and judge.get("name") else None


def suite_names(manifest: dict[str, Any]) -> list[str]:
    return [str(s["name"]) for s in manifest.get("suites") or [] if isinstance(s, dict) and "name" in s]
