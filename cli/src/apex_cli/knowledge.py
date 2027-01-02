"""Sync `knowledge/<kb>/` files into knowledge bases by file name and sha256."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from apex_cli.client import ApexClient, ApexError

KNOWLEDGE_DIR = "knowledge"
TEXT_SUFFIXES = {".md", ".txt"}
HASH_KEY = "sha256"


@dataclass(frozen=True)
class SyncPlan:
    upload: list[str]
    delete_ids: list[str]
    unchanged: list[str]


def sha256_of(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def plan_sync(local: dict[str, str], remote_rows: list[dict[str, Any]]) -> SyncPlan:
    """`local`: file name -> sha256. `remote_rows`: the KB's chunk rows (`id`, `source`, `metadata`).

    A file is uploaded when it is new or its hash differs; the rows of a changed file are deleted
    first. A remote file with no local counterpart is left alone (push never deletes what it does
    not own)."""
    remote_hash: dict[str, str | None] = {}
    rows_by_source: dict[str, list[str]] = {}
    for row in remote_rows:
        source = row.get("source")
        if not source:
            continue
        rows_by_source.setdefault(source, []).append(row["id"])
        remote_hash.setdefault(source, (row.get("metadata") or {}).get(HASH_KEY))
    upload = sorted(n for n, h in local.items() if remote_hash.get(n) != h)
    unchanged = sorted(n for n in local if n not in upload)
    stale = [i for n in upload for i in rows_by_source.get(n, [])]
    return SyncPlan(upload=upload, delete_ids=stale, unchanged=unchanged)


def read_knowledge_dir(directory: Path) -> dict[str, dict[str, str]]:
    """kb name -> {file name -> content}. Only .md and .txt files; others are skipped by the caller's report."""
    root = directory / KNOWLEDGE_DIR
    if not root.is_dir():
        return {}
    return {
        kb.name: {
            f.name: f.read_text(encoding="utf-8")
            for f in sorted(kb.iterdir())
            if f.is_file() and f.suffix.lower() in TEXT_SUFFIXES
        }
        for kb in sorted(root.iterdir())
        if kb.is_dir()
    }


def skipped_files(directory: Path) -> list[Path]:
    root = directory / KNOWLEDGE_DIR
    if not root.is_dir():
        return []
    return sorted(
        f for kb in root.iterdir() if kb.is_dir() for f in kb.iterdir()
        if f.is_file() and f.suffix.lower() not in TEXT_SUFFIXES
    )


def _find_or_create_kb(client: ApexClient, name: str) -> str:
    for kb in client.get("/knowledge/knowledge-bases"):
        if kb["name"] == name:
            return str(kb["id"])
    return str(client.post("/knowledge/knowledge-bases", {"name": name})["id"])


def sync_kb(client: ApexClient, kb_name: str, files: dict[str, str]) -> SyncPlan:
    kb_id = _find_or_create_kb(client, kb_name)
    base = f"/knowledge/knowledge-bases/{kb_id}/documents"
    plan = plan_sync({n: sha256_of(c) for n, c in files.items()}, client.get(base))
    if plan.delete_ids:
        client.post(f"{base}/bulk-delete", {"document_ids": plan.delete_ids})
    for name in plan.upload:
        client.post(
            base,
            {"documents": [{"content": files[name], "source": name, "metadata": {HASH_KEY: sha256_of(files[name])}}]},
        )
    return plan


def sync_all(client: ApexClient, directory: Path) -> dict[str, SyncPlan]:
    empty = [kb for kb, files in read_knowledge_dir(directory).items() if not files]
    if empty:
        raise ApexError(f"knowledge/{empty[0]} has no .md or .txt files")
    return {kb: sync_kb(client, kb, files) for kb, files in read_knowledge_dir(directory).items()}
