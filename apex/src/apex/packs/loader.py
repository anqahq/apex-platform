"""Read a pack folder into memory: the manifest plus its knowledge files, validated."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pydantic import ValidationError as SchemaError

from apex.core.exceptions import UnprocessableError, UnsupportedMediaError, ValidationError
from apex.manifest import Manifest
from apex.packs.archive import ZipLimits, extract_zip
from apex.packs.safe_yaml import UnsafeYamlError, load_untrusted

MANIFEST_FILE = "apex.yaml"
README_FILE = "README.md"
KNOWLEDGE_DIR = "knowledge"
UPLOADED_NAME = "upload"
MAX_MANIFEST_BYTES = 64 * 1024
MIME_BY_SUFFIX = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
}


@dataclass
class PackFile:
    """One knowledge file; satisfies the upload protocol of `apex.services.uploads`."""

    filename: str | None  # optional, as the upload protocol declares them
    content_type: str | None
    data: bytes = field(repr=False)
    size: int | None = field(init=False)

    def __post_init__(self) -> None:
        self.size = len(self.data)

    async def read(self) -> bytes:
        return self.data


@dataclass(frozen=True)
class Pack:
    name: str
    manifest: Manifest
    knowledge: dict[str, list[PackFile]]
    readme: str = ""


@dataclass(frozen=True)
class PackSummary:
    name: str
    agent_name: str
    description: str
    knowledge_bases: list[str]
    documents: int
    suites: int
    cases: int


def summarize(pack: Pack) -> PackSummary:
    suites = pack.manifest.suites
    return PackSummary(
        name=pack.name,
        agent_name=pack.manifest.agent.name,
        description=_description(pack.readme),
        knowledge_bases=sorted(pack.knowledge),
        documents=sum(len(files) for files in pack.knowledge.values()),
        suites=len(suites),
        cases=sum(len(s.cases) for s in suites),
    )


def _description(readme: str) -> str:
    """First paragraph of the README that is not a heading."""
    for block in readme.split("\n\n"):
        text = block.strip()
        if text and not text.startswith("#"):
            return " ".join(text.split())
    return ""


def _read_manifest(root: Path) -> Manifest:
    path = root / MANIFEST_FILE
    if path.is_symlink() or not path.is_file():
        raise ValidationError(f"{MANIFEST_FILE} not found in the pack.")
    if path.stat().st_size > MAX_MANIFEST_BYTES:
        raise UnprocessableError(f"{MANIFEST_FILE} is larger than {MAX_MANIFEST_BYTES // 1024} KB.")
    try:
        return Manifest.model_validate(load_untrusted(path.read_text(encoding="utf-8")))
    except UnsafeYamlError as exc:
        raise UnprocessableError(f"{MANIFEST_FILE}: {exc}.") from exc
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise UnprocessableError(f"{MANIFEST_FILE} is not valid YAML.") from exc
    except RecursionError as exc:
        raise UnprocessableError(f"{MANIFEST_FILE} is nested too deeply.") from exc
    except SchemaError as exc:
        detail = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise UnprocessableError(f"{MANIFEST_FILE} is invalid: {detail}") from exc
    except (ValueError, OverflowError) as exc:  # an impossible date or an oversized number in the YAML
        raise UnprocessableError(f"{MANIFEST_FILE} holds an invalid value (number out of range or impossible date).") from exc


def _read_knowledge(root: Path) -> dict[str, list[PackFile]]:
    """`knowledge/<kb>/<file>` only; every file must be of an allowed document type."""
    base = root / KNOWLEDGE_DIR
    if base.is_symlink():
        raise ValidationError("knowledge must be a folder, not a symlink.")
    knowledge: dict[str, list[PackFile]] = {}
    for path in sorted(base.rglob("*")) if base.is_dir() else []:
        if path.is_symlink():
            raise ValidationError(f"{path.relative_to(root)} is a symlink; symlinks are not allowed.")
        if not path.is_file():
            continue
        parts = path.relative_to(base).parts
        if len(parts) != 2:
            raise ValidationError(f"{path.relative_to(root)}: documents go in knowledge/<knowledge base>/<file>.")
        mime = MIME_BY_SUFFIX.get(path.suffix.lower())
        if mime is None:
            raise UnsupportedMediaError(
                f"Unsupported file type '{path.suffix}' for '{path.name}'. Allowed: pdf, txt, md, docx."
            )
        knowledge.setdefault(parts[0], []).append(PackFile(path.name, mime, path.read_bytes()))
    return knowledge


def load_pack(root: Path, name: str | None = None) -> Pack:
    """Load and validate the pack in `root`; `name` defaults to the folder name."""
    readme = root / README_FILE
    return Pack(
        name=name or root.name,
        manifest=_read_manifest(root),
        knowledge=_read_knowledge(root),
        readme=readme.read_text(encoding="utf-8", errors="replace") if readme.is_file() and not readme.is_symlink() else "",
    )


def pack_root(extracted: Path) -> Path:
    """The folder holding apex.yaml: the zip root, or its single top-level folder."""
    if (extracted / MANIFEST_FILE).is_file():
        return extracted
    folders = [p for p in extracted.iterdir() if p.is_dir()]
    if len(folders) == 1 and (folders[0] / MANIFEST_FILE).is_file():
        return folders[0]
    raise ValidationError(f"{MANIFEST_FILE} not found in the zip.")


def load_zip_pack(data: bytes, limits: ZipLimits = ZipLimits()) -> Pack:
    """Validate and extract a zip into a temp folder (always removed) and load the pack from it."""
    with tempfile.TemporaryDirectory(prefix="apex-pack-") as tmp:
        extracted = Path(tmp)
        extract_zip(data, extracted, limits)
        return load_pack(pack_root(extracted), name=UPLOADED_NAME)
