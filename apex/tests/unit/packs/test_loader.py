"""Loading a pack folder or zip: manifest, knowledge layout and MIME allowlist."""

from __future__ import annotations

import time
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


def _merge_bomb(levels: int = 12) -> bytes:
    lines = ["x0: &x0 {a: 1, b: 2}"] + [f"x{i}: &x{i} {{<<: [*x{i - 1}, *x{i - 1}], k{i}: 1}}" for i in range(1, levels)]
    return ("version: 1\nagent: {name: a}\n" + "\n".join(lines)).encode()


def _alias_bomb(levels: int = 10) -> bytes:
    lines = ["l0: &l0 [aaaaaaaaaa, bbbbbbbbbb]"] + [f"l{i}: &l{i} [*l{i - 1}, *l{i - 1}, *l{i - 1}, *l{i - 1}]" for i in range(1, levels)]
    return ("version: 1\nagent: {name: a}\njudge: {name: j, rubric: {r: *l%d}}\n" % (levels - 1) + "\n".join(lines)).encode()


@pytest.mark.parametrize(
    "manifest",
    [_merge_bomb(), _alias_bomb(), b"version: 1\nagent: &a {name: a}\n", b"version: 1\nagent: {<<: {name: a}}\n"],
    ids=["merge-key-bomb", "alias-bomb", "anchor", "inline-merge"],
)
def test_aliases_anchors_and_merge_keys_are_refused_quickly(tmp_path: Path, manifest: bytes):
    write(tmp_path, {"apex.yaml": manifest})
    started = time.monotonic()
    with pytest.raises(UnprocessableError, match="(?i)alias|anchor|merge"):
        load_pack(tmp_path)
    assert time.monotonic() - started < 2


def test_deeply_nested_yaml_is_422(tmp_path: Path):
    write(tmp_path, {"apex.yaml": b"[" * 5000})
    with pytest.raises(UnprocessableError, match="nested"):
        load_pack(tmp_path)


def test_oversize_manifest_is_422_without_parsing(tmp_path: Path):
    write(tmp_path, {"apex.yaml": b"version: 1\n# " + b"x" * (64 * 1024)})
    with pytest.raises(UnprocessableError, match="larger than 64 KB"):
        load_pack(tmp_path)


def test_oversize_manifest_in_a_zip_is_422():
    with pytest.raises(UnprocessableError, match="larger than"):
        load_zip_pack(make_zip({"apex.yaml": b"version: 1\n# " + b"x" * (64 * 1024)}))


@pytest.mark.parametrize("value", ["2024-13-45", "9" * 5000])
def test_impossible_date_or_huge_number_is_422(tmp_path: Path, value: str):
    write(tmp_path, {"apex.yaml": f"version: 1\nagent: {{name: a, x: {value}}}\n".encode()})
    with pytest.raises(UnprocessableError, match="invalid"):
        load_pack(tmp_path)
