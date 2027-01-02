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
MANAGED_KEY = "managed_by"
MANAGED_VALUE = "apex-cli"
PAGE_SIZE = 1000


@dataclass(frozen=True)
class SyncPlan:
    upload: list[str]
    delete_ids: list[str]
    unchanged: list[str]


def sha256_of(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def plan_sync(local: dict[str, str], remote_rows: list[dict[str, Any]]) -> SyncPlan:
    """`local`: file name -> sha256. `remote_rows`: the KB's chunk rows (`id`, `source`, `metadata`).

    Only rows the CLI uploaded (metadata `managed_by` = apex-cli) count: a file is uploaded when it is
    new or its hash differs, and the rows of a changed file are deleted first. Documents added any
    other way, and files removed from the folder, are never touched."""
    remote_hash: dict[str, str | None] = {}
    rows_by_source: dict[str, list[str]] = {}
    for row in remote_rows:
        meta = row.get("metadata") or {}
        source = row.get("source")
        if not source or meta.get(MANAGED_KEY) != MANAGED_VALUE:
            continue
        rows_by_source.setdefault(source, []).append(row["id"])
        remote_hash.setdefault(source, meta.get(HASH_KEY))
    upload = sorted(n for n, h in local.items() if remote_hash.get(n) != h)
    unchanged = sorted(n for n in local if n not in upload)
    stale = [i for n in upload for i in rows_by_source.get(n, [])]
    return SyncPlan(upload=upload, delete_ids=stale, unchanged=unchanged)


@dataclass(frozen=True)
class Scan:
    kbs: dict[str, dict[str, str]]
    skipped: list[Path]


def _inside(path: Path, root: Path) -> bool:
    return path.resolve().is_relative_to(root)


def scan_knowledge_dir(directory: Path) -> Scan:
    """kb name -> {file name -> content} for `knowledge/<kb>/*.md|*.txt`, plus other files (skipped).

    Symlinks are refused at every level and every path must resolve under `knowledge/`, so a push
    can never read a file outside the folder."""
    root = directory / KNOWLEDGE_DIR
    if root.is_symlink():
        raise ApexError(f"{root} is a symlink; symlinks are not followed")
    if not root.is_dir():
        return Scan({}, [])
    resolved_root = root.resolve()
    kbs: dict[str, dict[str, str]] = {}
    skipped: list[Path] = []
    for kb in sorted(root.iterdir()):
        if kb.is_symlink() or (kb.is_dir() and not _inside(kb, resolved_root)):
            raise ApexError(f"{kb} is a symlink; symlinks are not followed")
        if not kb.is_dir():
            continue
        files: dict[str, str] = {}
        for f in sorted(kb.iterdir()):
            if f.is_symlink() or not _inside(f, resolved_root):
                raise ApexError(f"{f} is a symlink; symlinks are not followed")
            if not f.is_file():
                continue
            if f.suffix.lower() not in TEXT_SUFFIXES:
                skipped.append(f)
                continue
            try:
                files[f.name] = f.read_text(encoding="utf-8")
            except UnicodeDecodeError as exc:
                raise ApexError(f"{f} is not valid UTF-8") from exc
        kbs[kb.name] = files
    return Scan(kbs, skipped)


def list_all_documents(client: ApexClient, base: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    while True:
        page = client.get(base, skip=len(rows), limit=PAGE_SIZE)
        rows += page
        if len(page) < PAGE_SIZE:
            return rows


def _find_or_create_kb(client: ApexClient, name: str) -> str:
    for kb in client.get("/knowledge/knowledge-bases"):
        if kb["name"] == name:
            return str(kb["id"])
    return str(client.post("/knowledge/knowledge-bases", {"name": name})["id"])


def sync_kb(client: ApexClient, kb_name: str, files: dict[str, str]) -> SyncPlan:
    kb_id = _find_or_create_kb(client, kb_name)
    base = f"/knowledge/knowledge-bases/{kb_id}/documents"
    plan = plan_sync({n: sha256_of(c) for n, c in files.items()}, list_all_documents(client, base))
    if plan.delete_ids:
        client.post(f"{base}/bulk-delete", {"document_ids": plan.delete_ids})
    for name in plan.upload:
        client.post(
            base,
            {"documents": [{"content": files[name], "source": name, "metadata": {HASH_KEY: sha256_of(files[name]), MANAGED_KEY: MANAGED_VALUE}}]},
        )
    return plan


def sync_all(client: ApexClient, kbs: dict[str, dict[str, str]]) -> dict[str, SyncPlan]:
    empty = [kb for kb, files in kbs.items() if not files]
    if empty:
        raise ApexError(f"knowledge/{empty[0]} has no .md or .txt files")
    return {kb: sync_kb(client, kb, files) for kb, files in kbs.items()}
