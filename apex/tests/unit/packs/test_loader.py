"""Loading a pack folder or zip: manifest, knowledge layout and MIME allowlist."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("yaml")

from apex.core.exceptions import UnprocessableError, UnsupportedMediaError, ValidationError  # noqa: E402
from apex.packs import load_pack, load_zip_pack, summarize  # noqa: E402
from apex.packs.loader import _description  # noqa: E402
from .zips import make_zip  # noqa: E402

MANIFEST = b"""version: 1
agent: {name: helper, knowledge: [handbook]}
suites: [{name: faq, cases: [{name: q1, turns: [hi]}]}]
"""


def write(root: Path, files: dict[str, bytes]) -> Path:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return root


def test_loads_manifest_and_knowledge(tmp_path: Path):
    write(tmp_path, {"apex.yaml": MANIFEST, "README.md": b"# Title\n\nAnswers policy questions.\n\nMore.", "knowledge/handbook/a.md": b"x", "knowledge/handbook/b.txt": b"y"})
    pack = load_pack(tmp_path, "hr")
    assert pack.manifest.agent.name == "helper"
    assert [f.filename for f in pack.knowledge["handbook"]] == ["a.md", "b.txt"]
    assert pack.knowledge["handbook"][0].content_type == "text/markdown"
    summary = summarize(pack)
    assert (summary.name, summary.documents, summary.cases) == ("hr", 2, 1)
    assert summary.description == "Answers policy questions."


def test_description_skips_headings():
    assert _description("# A\n\n## B\n\nFirst\nline.\n\nSecond") == "First line."
    assert _description("") == ""


def test_unsupported_document_type_is_refused(tmp_path: Path):
    write(tmp_path, {"apex.yaml": MANIFEST, "knowledge/handbook/run.exe": b"MZ"})
    with pytest.raises(UnsupportedMediaError):
        load_pack(tmp_path)


def test_documents_must_sit_one_level_below_knowledge(tmp_path: Path):
    write(tmp_path, {"apex.yaml": MANIFEST, "knowledge/a.md": b"x"})
    with pytest.raises(ValidationError):
        load_pack(tmp_path)


def test_symlinked_document_is_refused(tmp_path: Path):
    write(tmp_path, {"apex.yaml": MANIFEST})
    (tmp_path / "knowledge" / "handbook").mkdir(parents=True)
    (tmp_path / "knowledge" / "handbook" / "a.md").symlink_to("/etc/hostname")
    with pytest.raises(ValidationError, match="symlink"):
        load_pack(tmp_path)


@pytest.mark.parametrize("body", [b"version: 2\nagent: {name: x}", b"not: [valid", b"- a list", b"version: 1\nagent: {name: x}\nextra: 1"])
def test_invalid_manifest_is_refused(tmp_path: Path, body: bytes):
    write(tmp_path, {"apex.yaml": body})
    with pytest.raises(UnprocessableError):
        load_pack(tmp_path)


def test_missing_manifest(tmp_path: Path):
    with pytest.raises(ValidationError, match="not found"):
        load_pack(tmp_path)


def test_zip_with_files_at_root_or_in_one_folder():
    files = {"apex.yaml": MANIFEST, "knowledge/handbook/a.md": b"x"}
    assert load_zip_pack(make_zip(files)).manifest.agent.name == "helper"
    nested = load_zip_pack(make_zip({f"hr/{n}": c for n, c in files.items()}))
    assert nested.knowledge["handbook"][0].data == b"x"


def test_zip_without_manifest_is_refused():
    with pytest.raises(ValidationError, match="apex.yaml"):
        load_zip_pack(make_zip({"README.md": b"x"}))


def test_zip_temp_dir_is_removed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    with pytest.raises(ValidationError):
        load_zip_pack(make_zip({"README.md": b"x"}))
    load_zip_pack(make_zip({"apex.yaml": MANIFEST}))
    assert list(tmp_path.iterdir()) == []
