import io
import subprocess
import zipfile
from pathlib import Path

import pytest

from apex_cli import pack
from apex_cli.cli import app
from apex_cli.client import ApexError


def make_pack(root: Path) -> Path:
    (root / "knowledge" / "hb").mkdir(parents=True)
    (root / "apex.yaml").write_text("version: 1\nagent: {name: helper}\n")
    (root / "README.md").write_text("# Pack")
    (root / "knowledge" / "hb" / "a.md").write_text("doc")
    (root / "knowledge" / "hb" / "logo.png").write_bytes(b"\x89PNG")
    (root / "notes.txt").write_text("not part of the pack")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("x")
    return root


def names(data: bytes) -> list[str]:
    return sorted(zipfile.ZipFile(io.BytesIO(data)).namelist())


def test_zip_holds_only_pack_files(tmp_path):
    assert names(pack.build_zip(make_pack(tmp_path))) == ["README.md", "apex.yaml", "knowledge/hb/a.md"]


def test_zip_entries_are_regular_files(tmp_path):
    info = zipfile.ZipFile(io.BytesIO(pack.build_zip(make_pack(tmp_path)))).infolist()[0]
    assert info.external_attr >> 16 == 0o100644


def test_symlinked_document_is_refused(tmp_path):
    make_pack(tmp_path)
    (tmp_path / "knowledge" / "hb" / "link.md").symlink_to("/etc/hostname")
    with pytest.raises(ApexError, match="symlink"):
        pack.build_zip(tmp_path)


def test_folder_without_manifest_is_refused(tmp_path):
    with pytest.raises(ApexError, match="apex.yaml not found"):
        pack.build_zip(tmp_path)


@pytest.mark.parametrize(
    ("source", "expected"),
    [("https://github.com/x/y.git", True), ("git@github.com:x/y.git", True), ("ssh://git@h/x", True), ("packs/hr", False), ("./x", False), ("-uhoh", False)],
)
def test_git_url_detection(source, expected):
    assert pack.is_git_url(source) is expected


def test_install_from_folder_uploads_the_zip(api, runner, tmp_path):
    api.on("POST", "/packs/install", {"agent_id": "a1", "agent_name": "helper", "documents": 1})
    result = runner.invoke(app, ["pack", "install", str(make_pack(tmp_path))])
    assert result.exit_code == 0, result.output
    assert "installed agent helper" in result.output
    assert api.calls[-1][1] == "/packs/install"


def test_install_reports_api_rejection(api, runner, tmp_path):
    import httpx

    api.on("POST", "/packs/install", httpx.Response(409, json={"detail": "Agent 'helper' already exists"}))
    result = runner.invoke(app, ["pack", "install", str(make_pack(tmp_path))])
    assert result.exit_code == 2 and "already exists" in result.output


def test_install_from_git_url_clones_locally(api, runner, tmp_path, monkeypatch):
    seen: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        seen.append(cmd)
        make_pack(Path(cmd[-1]))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(pack.subprocess, "run", fake_run)
    api.on("POST", "/packs/install", {"agent_id": "a1", "agent_name": "helper", "documents": 1})
    result = runner.invoke(app, ["pack", "install", "https://example.com/x/pack.git"])
    assert result.exit_code == 0, result.output
    assert seen[0][:2] == ["git", "-c"] and "--" in seen[0] and "https://example.com/x/pack.git" in seen[0]


def test_git_path_must_stay_inside_the_repo(api, runner, tmp_path, monkeypatch):
    monkeypatch.setattr(pack.subprocess, "run", lambda cmd, **kw: make_pack(Path(cmd[-1])) and subprocess.CompletedProcess(cmd, 0))
    result = runner.invoke(app, ["pack", "install", "https://example.com/x.git", "--path", "../.."])
    assert result.exit_code == 2 and "inside the repository" in result.output


def test_symlinked_knowledge_folder_is_refused(tmp_path):
    make_pack(tmp_path)
    other = tmp_path.parent / (tmp_path.name + "-other")
    (other / "hb").mkdir(parents=True)
    (other / "hb" / "a.md").write_text("doc")
    import shutil

    shutil.rmtree(tmp_path / "knowledge")
    (tmp_path / "knowledge").symlink_to(other)
    with pytest.raises(ApexError, match="symlink"):
        pack.pack_files(tmp_path)


def test_symlinked_knowledge_base_folder_is_refused(tmp_path):
    make_pack(tmp_path)
    other = tmp_path.parent / (tmp_path.name + "-kb")
    other.mkdir()
    (tmp_path / "knowledge" / "linked").symlink_to(other)
    with pytest.raises(ApexError, match="symlink"):
        pack.pack_files(tmp_path)
