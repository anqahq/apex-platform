"""`apex pack install`: zip a pack folder (or a locally cloned git repo) for the upload endpoint."""

from __future__ import annotations

import io
import os
import re
import subprocess
import tempfile
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from apex_cli.client import ApexError

MANIFEST_NAME = "apex.yaml"
README_NAME = "README.md"
KNOWLEDGE_DIR = "knowledge"
DOCUMENT_SUFFIXES = {".md", ".txt", ".pdf", ".docx", ".doc"}
GIT_TIMEOUT_SECONDS = 120
_GIT_URL = re.compile(r"^(https?://|ssh://|git@[\w.-]+:|git://)")
REGULAR_FILE_MODE = 0o100644 << 16


def is_git_url(source: str) -> bool:
    return bool(_GIT_URL.match(source))


@contextmanager
def clone(url: str) -> Iterator[Path]:
    """Shallow-clone `url` into a temp folder that is removed afterwards. Only git runs; nothing is fetched by the server."""
    with tempfile.TemporaryDirectory(prefix="apex-pack-") as tmp:
        target = Path(tmp) / "repo"
        try:
            subprocess.run(
                ["git", "-c", "protocol.ext.allow=never", "clone", "--depth", "1", "--quiet", "--", url, str(target)],
                check=True,
                capture_output=True,
                timeout=GIT_TIMEOUT_SECONDS,
                env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            )
        except FileNotFoundError as exc:
            raise ApexError("git is not installed") from exc
        except subprocess.TimeoutExpired as exc:
            raise ApexError("git clone timed out") from exc
        except subprocess.CalledProcessError as exc:
            raise ApexError(f"git clone failed: {exc.stderr.decode(errors='replace').strip()[-300:]}") from exc
        yield target


def pack_files(directory: Path) -> list[Path]:
    """The files a pack consists of: apex.yaml, README.md and knowledge/<kb>/<document>. Symlinks are refused."""
    if not (directory / MANIFEST_NAME).is_file():
        raise ApexError(f"{directory / MANIFEST_NAME} not found")
    files: list[Path] = []
    for path in sorted(directory.rglob("*")):
        rel = path.relative_to(directory)
        if rel.parts[0] == ".git" or not (path.is_file() or path.is_symlink()):
            continue
        if path.is_symlink() and (rel.parts[0] == KNOWLEDGE_DIR or rel.as_posix() in (MANIFEST_NAME, README_NAME)):
            raise ApexError(f"{path} is a symlink; symlinks are not followed")
        in_pack = rel.as_posix() in (MANIFEST_NAME, README_NAME) or (
            rel.parts[0] == KNOWLEDGE_DIR and len(rel.parts) == 3 and path.suffix.lower() in DOCUMENT_SUFFIXES
        )
        if not in_pack:
            continue
        files.append(path)
    return files


def build_zip(directory: Path) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in pack_files(directory):
            info = zipfile.ZipInfo(path.relative_to(directory).as_posix(), date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = REGULAR_FILE_MODE
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, path.read_bytes())
    return buffer.getvalue()
