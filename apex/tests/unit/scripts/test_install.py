import base64
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
INSTALL = ROOT / "scripts" / "install.sh"

pytestmark = pytest.mark.skipif(
    shutil.which("sh") is None or shutil.which("openssl") is None, reason="sh/openssl missing"
)


def _run(target: Path, **env: str) -> subprocess.CompletedProcess[str]:
    base = {k: v for k, v in os.environ.items() if not k.startswith("APEX_")}
    base.update(APEX_INSTALL_DIR=str(target), **env)
    return subprocess.run(
        ["sh", str(INSTALL), "--non-interactive", "--no-start"],
        env=base, capture_output=True, text=True, check=False,
    )


def _parse(path: Path) -> dict[str, str]:
    pairs = (ln.split("=", 1) for ln in path.read_text().splitlines() if "=" in ln and not ln.startswith("#"))
    return {k: v.removeprefix("'").removesuffix("'") for k, v in pairs}


def test_local_install_writes_env(tmp_path):
    res = _run(tmp_path)
    assert res.returncode == 0, res.stderr
    env_file = tmp_path / ".env"
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600
    env = _parse(env_file)
    assert env["APEX_BOOTSTRAP_PROVIDER"] == "ollama"
    assert env["APEX_BOOTSTRAP_MODEL"] == "qwen2.5:3b"
    assert env["APEX_BOOTSTRAP_BASE_URL"] == "http://ollama:11434/v1"
    assert env["APEX_ALLOW_PRIVATE_MODEL_URLS"] == "true"
    assert env["COMPOSE_PROFILES"] == "local"
    assert len(env["SECRET_KEY"]) == 64 and len(env["POSTGRES_PASSWORD"]) == 48
    assert len(base64.urlsafe_b64decode(env["APEX_ENCRYPTION_KEY"])) == 32
    for secret in ("SECRET_KEY", "POSTGRES_PASSWORD", "APEX_ENCRYPTION_KEY"):
        assert env[secret] not in res.stdout + res.stderr
    assert (tmp_path / "docker-compose.release.yml").exists()


def test_existing_env_is_never_overwritten(tmp_path):
    (tmp_path / ".env").write_text("SECRET_KEY=mine\n")
    res = _run(tmp_path)
    assert res.returncode == 0, res.stderr
    assert (tmp_path / ".env").read_text() == "SECRET_KEY=mine\n"


def test_cloud_install_keeps_key_out_of_output(tmp_path):
    res = _run(
        tmp_path, APEX_INSTALL_MODE="cloud", APEX_BOOTSTRAP_PROVIDER="anthropic",
        APEX_BOOTSTRAP_MODEL="claude-3-5-haiku-latest", APEX_BOOTSTRAP_API_KEY="sk-test-123",
    )
    assert res.returncode == 0, res.stderr
    env = _parse(tmp_path / ".env")
    assert env["APEX_BOOTSTRAP_API_KEY"] == "sk-test-123"
    assert "COMPOSE_PROFILES" not in env and "APEX_ALLOW_PRIVATE_MODEL_URLS" not in env
    assert "sk-test-123" not in res.stdout + res.stderr


def test_cloud_without_key_fails(tmp_path):
    res = _run(tmp_path, APEX_INSTALL_MODE="cloud")
    assert res.returncode != 0
    assert not (tmp_path / ".env").exists()


def test_unsupported_provider_fails(tmp_path):
    res = _run(tmp_path, APEX_INSTALL_MODE="cloud", APEX_BOOTSTRAP_PROVIDER="nope", APEX_BOOTSTRAP_API_KEY="k")
    assert res.returncode != 0 and not (tmp_path / ".env").exists()


def test_cloud_model_defaults_per_provider(tmp_path):
    res = _run(tmp_path, APEX_INSTALL_MODE="cloud", APEX_BOOTSTRAP_PROVIDER="anthropic", APEX_BOOTSTRAP_API_KEY="k$1")
    assert res.returncode == 0, res.stderr
    env = _parse(tmp_path / ".env")
    assert env["APEX_BOOTSTRAP_MODEL"].startswith("claude") and env["APEX_BOOTSTRAP_API_KEY"] == "k$1"


def test_no_terminal_without_flag_fails(tmp_path):
    base = {k: v for k, v in os.environ.items() if not k.startswith("APEX_")}
    res = subprocess.run(
        ["setsid", "-w", "sh", str(INSTALL), "--no-start"], env={**base, "APEX_INSTALL_DIR": str(tmp_path)},
        stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False,
    ) if shutil.which("setsid") else None
    if res is None:
        pytest.skip("setsid missing")
    assert res.returncode != 0 and not (tmp_path / ".env").exists()
