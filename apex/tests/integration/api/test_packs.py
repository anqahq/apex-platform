"""Integration tests for the pack endpoints (list, install built-in, install zip).

Requires DATABASE_URL env var (real Postgres). Skipped otherwise.
"""

from __future__ import annotations

import io
import os
import uuid
import zipfile
from pathlib import Path

import pytest
from httpx import AsyncClient

from tests.integration.api.conftest import create_org_with_agent

pytestmark = [
    pytest.mark.skipif(not os.getenv("DATABASE_URL"), reason="DATABASE_URL not set — skipping integration tests"),
]


def pack_files(suffix: str) -> dict[str, bytes]:
    manifest = f"""version: 1
agent:
  name: pack-agent-{suffix}
  instructions: Answer from the handbook.
  knowledge: [handbook-{suffix}]
judge:
  name: pack-judge-{suffix}
  rubric: {{accuracy: "1-5"}}
suites:
  - name: faq-{suffix}
    cases:
      - {{name: leave, turns: ["How many days of leave?"]}}
"""
    return {
        "apex.yaml": manifest.encode(),
        "README.md": b"# Pack\n\nA test pack.",
        f"knowledge/handbook-{suffix}/leave.md": b"Employees get 25 days of paid leave per year.",
        f"knowledge/handbook-{suffix}/notes.txt": b"Remote work is allowed two days a week.",
    }


def zipped(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


async def install_zip(client: AsyncClient, headers: dict, data: bytes):
    return await client.post("/api/v1/packs/install", headers=headers, files={"file": ("pack.zip", data, "application/zip")})


@pytest.mark.asyncio
async def test_install_zip_creates_agent_knowledge_and_suite(client: AsyncClient):
    org = await create_org_with_agent(client)
    suffix = uuid.uuid4().hex[:6]
    resp = await install_zip(client, org.headers, zipped(pack_files(suffix)))
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["agent_name"] == f"pack-agent-{suffix}" and body["documents"] == 2
    kb_id = body["knowledge_base_ids"][f"handbook-{suffix}"]

    agent = (await client.get(f"/api/v1/agents/{body['agent_id']}", headers=org.headers)).json()
    assert agent["system_message"] == "Answer from the handbook."
    docs = await client.get(f"/api/v1/knowledge/knowledge-bases/{kb_id}/documents", headers=org.headers)
    assert {d["source"] for d in docs.json()} == {"leave.md", "notes.txt"}
    suites = (await client.get("/api/v1/evaluation/test-suites", headers=org.headers)).json()["items"]
    assert [s["name"] for s in suites] == [f"faq-{suffix}"]


@pytest.mark.asyncio
async def test_second_install_conflicts_and_leaves_nothing_behind(client: AsyncClient):
    org = await create_org_with_agent(client)
    data = zipped(pack_files(uuid.uuid4().hex[:6]))
    assert (await install_zip(client, org.headers, data)).status_code == 201
    kbs = len((await client.get("/api/v1/knowledge/knowledge-bases", headers=org.headers)).json())
    assert (await install_zip(client, org.headers, data)).status_code == 409
    assert len((await client.get("/api/v1/knowledge/knowledge-bases", headers=org.headers)).json()) == kbs


@pytest.mark.asyncio
async def test_unknown_tool_is_422_and_creates_no_knowledge_base(client: AsyncClient):
    org = await create_org_with_agent(client)
    suffix = uuid.uuid4().hex[:6]
    files = pack_files(suffix)
    files["apex.yaml"] = files["apex.yaml"].replace(b"  instructions:", b"  tools: [ghost]\n  instructions:")
    before = len((await client.get("/api/v1/knowledge/knowledge-bases", headers=org.headers)).json())
    resp = await install_zip(client, org.headers, zipped(files))
    assert resp.status_code == 422 and "ghost" in resp.text
    assert len((await client.get("/api/v1/knowledge/knowledge-bases", headers=org.headers)).json()) == before


@pytest.mark.asyncio
async def test_unsafe_zip_is_refused(client: AsyncClient):
    org = await create_org_with_agent(client)
    resp = await install_zip(client, org.headers, zipped({**pack_files("x"), "../evil.md": b"x"}))
    assert resp.status_code == 400, resp.text
    resp = await install_zip(client, org.headers, zipped({**pack_files("y"), "knowledge/kb/run.exe": b"MZ"}))
    assert resp.status_code == 415, resp.text
    assert (await install_zip(client, org.headers, b"not a zip")).status_code == 400


@pytest.mark.asyncio
async def test_builtin_pack_list_and_install(client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from apex.core.config import settings

    suffix = uuid.uuid4().hex[:6]
    for name, content in pack_files(suffix).items():
        target = tmp_path / "packs" / "demo" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    monkeypatch.setattr(settings, "packs_dir", str(tmp_path / "packs"))
    org = await create_org_with_agent(client)

    listed = await client.get("/api/v1/packs", headers=org.headers)
    assert listed.status_code == 200, listed.text
    assert [(p["name"], p["documents"], p["cases"], p["description"]) for p in listed.json()] == [("demo", 2, 1, "A test pack.")]

    assert (await client.post("/api/v1/packs/missing/install", headers=org.headers)).status_code == 404
    assert (await client.post("/api/v1/packs/demo/install", headers=org.headers)).status_code == 201


@pytest.mark.asyncio
async def test_packs_are_scoped_to_the_callers_org(client: AsyncClient):
    first = await create_org_with_agent(client)
    second = await create_org_with_agent(client)
    data = zipped(pack_files(uuid.uuid4().hex[:6]))
    assert (await install_zip(client, first.headers, data)).status_code == 201
    assert (await install_zip(client, second.headers, data)).status_code == 201


@pytest.mark.asyncio
async def test_install_needs_authentication(client: AsyncClient):
    assert (await client.get("/api/v1/packs")).status_code in (401, 403)
    assert (await client.post("/api/v1/packs/install", files={"file": ("p.zip", b"x")})).status_code in (401, 403)


async def _key_headers(client: AsyncClient, admin: dict, scopes: list[str]) -> dict:
    resp = await client.post(
        "/api/v1/api-keys", headers=admin, json={"name": f"k-{uuid.uuid4().hex[:6]}", "scopes": scopes}
    )
    assert resp.status_code == 201, resp.text
    return {"Authorization": f"Bearer {resp.json()['plaintext_key']}"}


@pytest.mark.asyncio
async def test_install_needs_agent_and_knowledge_write_scopes(client: AsyncClient):
    org = await create_org_with_agent(client)
    data = zipped(pack_files(uuid.uuid4().hex[:6]))
    for scopes in (["agents:read", "knowledge:read"], ["agents:write"], ["knowledge:write"]):
        headers = await _key_headers(client, org.headers, scopes)
        assert (await install_zip(client, headers, data)).status_code == 403, scopes
        assert (await client.post("/api/v1/packs/demo/install", headers=headers)).status_code == 403, scopes
    both = await _key_headers(client, org.headers, ["agents:write", "knowledge:write"])
    assert (await install_zip(client, both, data)).status_code == 201
