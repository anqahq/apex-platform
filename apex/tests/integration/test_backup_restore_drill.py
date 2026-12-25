"""Restore drill against real Postgres: scripts/backup.sh, drop + recreate, scripts/restore.sh --yes."""

import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path
from urllib.parse import unquote, urlparse

import pytest

ROOT = Path(__file__).resolve().parents[3]
DATABASE_URL = os.getenv("DATABASE_URL")

pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set")


def _major(version_output: str) -> int:
    match = re.search(r"(\d+)(?:\.\d+)*", version_output.split(")", 1)[-1])
    assert match, version_output
    return int(match.group(1))


@pytest.fixture
def server():
    for tool in ("psql", "pg_dump", "pg_restore"):
        if shutil.which(tool) is None:
            pytest.skip(f"{tool} not installed on this runner")
    url = urlparse((DATABASE_URL or "").replace("+asyncpg", ""))
    env = {
        **os.environ,
        "PGPASSWORD": unquote(url.password or ""),
        "PGHOST": url.hostname or "localhost",
        "PGPORT": str(url.port or 5432),
        "PGUSER": unquote(url.username or "postgres"),
    }
    server_major = int(
        subprocess.run(
            ["psql", "-d", "postgres", "-Atc", "SHOW server_version_num"],
            env=env, capture_output=True, text=True, check=True,
        ).stdout.strip()
    ) // 10000
    dump_major = _major(subprocess.run(["pg_dump", "--version"], capture_output=True, text=True).stdout)
    if dump_major != server_major:
        pytest.skip(f"pg_dump major version {dump_major} does not match server {server_major}")
    return env


def _psql(env: dict, db: str, sql: str) -> str:
    return subprocess.run(
        ["psql", "-d", db, "-v", "ON_ERROR_STOP=1", "-Atc", sql],
        env=env, capture_output=True, text=True, check=True,
    ).stdout.strip()


def _script(name: str, env: dict, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(ROOT / "scripts" / name), *args], env=env, capture_output=True, text=True
    )


def test_backup_then_restore_brings_the_row_back(server: dict, tmp_path: Path) -> None:
    db = f"apex_drill_{uuid.uuid4().hex[:8]}"
    env = {
        **server,
        "BACKUP_DATABASE_URL": f"postgresql://{server['PGUSER']}@{server['PGHOST']}:{server['PGPORT']}/{db}",
        "BACKUP_DIR": str(tmp_path / "backups"),
    }
    _psql(server, "postgres", f'CREATE DATABASE "{db}"')
    try:
        _psql(server, db, "CREATE EXTENSION vector")
        _psql(server, db, "CREATE TABLE drill (id int primary key, note text, emb vector(3))")
        _psql(server, db, "INSERT INTO drill VALUES (1, 'survives', '[1,2,3]')")

        backup = _script("backup.sh", env)
        assert backup.returncode == 0, backup.stderr
        dumps = list((tmp_path / "backups").glob("apex-*.dump"))
        assert len(dumps) == 1

        _psql(server, "postgres", f'DROP DATABASE "{db}" WITH (FORCE)')
        _psql(server, "postgres", f'CREATE DATABASE "{db}"')

        restore = _script("restore.sh", env, "--yes", str(dumps[0]))
        assert restore.returncode == 0, restore.stderr
        assert _psql(server, db, "SELECT note || ' ' || emb::text FROM drill WHERE id = 1") == "survives [1,2,3]"
    finally:
        _psql(server, "postgres", f'DROP DATABASE IF EXISTS "{db}" WITH (FORCE)')
