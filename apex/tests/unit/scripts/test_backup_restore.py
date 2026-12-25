import os
import shutil
import stat
import tempfile
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
BACKUP = ROOT / "scripts" / "backup.sh"
RESTORE = ROOT / "scripts" / "restore.sh"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash missing")

FAKE = """#!/usr/bin/env bash
name="$(basename "$0")"
echo "$name $*" >> "$FAKE_LOG"
if [[ "$name" == docker ]]; then
  shift 4  # compose exec -T postgres
  name="$1"; shift
  echo "docker-inner $name $*" >> "$FAKE_LOG"
fi
case "$name" in
  pg_dump) echo "PGDMP-fake" ;;
  pg_restore)
    cat > /dev/null
    if [[ " $* " == *" --list "* ]]; then exit "${FAKE_LIST_RC:-0}"; fi ;;
esac
"""


def _can_exec(d: Path) -> bool:
    probe = d / "probe"
    probe.write_text("#!/bin/sh\nexit 0\n")
    probe.chmod(0o755)
    try:
        subprocess.run([str(probe)], check=True)
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


@pytest.fixture
def env(tmp_path):
    bin_dir = Path(tempfile.mkdtemp(prefix="fakebin-", dir=tmp_path))
    if not _can_exec(bin_dir):  # tmp may be mounted noexec
        shutil.rmtree(bin_dir)
        bin_dir = Path(tempfile.mkdtemp(prefix="fakebin-", dir=Path(__file__).parent))
    for tool in ("docker", "pg_dump", "pg_restore", "psql"):
        p = bin_dir / tool
        p.write_text(FAKE)
        p.chmod(0o755)
    log = tmp_path / "calls.log"
    log.touch()
    yield {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "FAKE_LOG": str(log),
        "BACKUP_DIR": str(tmp_path / "backups"),
    }
    shutil.rmtree(bin_dir, ignore_errors=True)


def run(script, *args, env):
    return subprocess.run(
        ["bash", str(script), *args], env=env, capture_output=True, text=True
    )


def log_of(env):
    return Path(env["FAKE_LOG"]).read_text()


def test_backup_name_modes_and_docker_default(env):
    r = run(BACKUP, env=env)
    assert r.returncode == 0, r.stderr
    d = Path(env["BACKUP_DIR"])
    files = list(d.glob("apex-*.dump"))
    assert len(files) == 1
    import re

    assert re.fullmatch(r"apex-\d{8}T\d{6}Z\.dump", files[0].name)
    assert stat.S_IMODE(files[0].stat().st_mode) == 0o600
    assert stat.S_IMODE(d.stat().st_mode) == 0o700
    assert files[0].read_text().startswith("PGDMP")
    assert "pg_dump --format=custom -U postgres -d apex_db" in log_of(env)
    assert not list(d.glob(".apex-backup.*"))


def test_backup_retention_keeps_newest(env):
    d = Path(env["BACKUP_DIR"])
    d.mkdir()
    names = [f"apex-2020010{i}T000000Z.dump" for i in range(1, 6)]
    for n in names:
        (d / n).write_text("x")
    r = run(BACKUP, env={**env, "BACKUP_KEEP": "3"})
    assert r.returncode == 0, r.stderr
    left = sorted(p.name for p in d.glob("apex-*.dump"))
    assert len(left) == 3
    assert names[0] not in left and names[1] not in left and names[2] not in left
    assert names[4] in left and names[3] in left


def test_backup_external_url_uses_local_pg_dump(env):
    url = "postgresql://u@db.example:5432/apex"
    r = run(BACKUP, env={**env, "BACKUP_DATABASE_URL": url})
    assert r.returncode == 0, r.stderr
    log = log_of(env)
    assert f"pg_dump --format=custom --dbname {url}" in log
    assert "docker" not in log


def test_backup_rejects_password_in_url(env):
    r = run(BACKUP, env={**env, "BACKUP_DATABASE_URL": "postgresql://u:secret@h/db"})
    assert r.returncode != 0
    assert "secret" not in r.stdout + r.stderr


def test_restore_requires_yes(env, tmp_path):
    dump = tmp_path / "a.dump"
    dump.write_text("x")
    r = run(RESTORE, str(dump), env=env)
    assert r.returncode != 0
    assert "--yes" in r.stderr
    assert "pg_restore" not in log_of(env)


def test_restore_lists_then_restores(env, tmp_path):
    dump = tmp_path / "a.dump"
    dump.write_text("x")
    r = run(RESTORE, "--yes", str(dump), env=env)
    assert r.returncode == 0, r.stderr
    lines = [ln for ln in log_of(env).splitlines() if ln.startswith("docker-inner")]
    assert "pg_restore --list" in lines[0]
    assert "CREATE EXTENSION IF NOT EXISTS vector" in lines[1]
    assert "pg_restore --clean --if-exists --no-owner --single-transaction --exit-on-error --dbname apex_db -U postgres" in lines[2]


def test_restore_aborts_when_list_fails(env, tmp_path):
    dump = tmp_path / "a.dump"
    dump.write_text("x")
    r = run(RESTORE, "--yes", str(dump), env={**env, "FAKE_LIST_RC": "1"})
    assert r.returncode != 0
    log = log_of(env)
    assert "--list" in log
    assert "--clean" not in log and "psql" not in log


def test_restore_external_url(env, tmp_path):
    dump = tmp_path / "a.dump"
    dump.write_text("x")
    url = "postgresql://u@db.example/apex"
    r = run(RESTORE, "--yes", str(dump), env={**env, "BACKUP_DATABASE_URL": url})
    assert r.returncode == 0, r.stderr
    log = log_of(env)
    assert f"pg_restore --clean --if-exists --no-owner --single-transaction --exit-on-error --dbname {url}" in log
    assert "docker" not in log
