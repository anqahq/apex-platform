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


async def _kb_count(client: AsyncClient, headers: dict) -> int:
    return len((await client.get("/api/v1/knowledge/knowledge-bases", headers=headers)).json())


@pytest.mark.asyncio
async def test_failure_after_ingestion_removes_knowledge_bases_and_a_retry_succeeds(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    from apex.core.exceptions import UnprocessableError
    from apex.services.manifest_service import ManifestService

    org = await create_org_with_agent(client)
    data = zipped(pack_files(uuid.uuid4().hex[:6]))
    before = await _kb_count(client, org.headers)

    async def boom(*_args, **_kwargs):
        raise UnprocessableError("boom after ingestion")

    with monkeypatch.context() as patched:
        patched.setattr(ManifestService, "apply", boom)
        resp = await install_zip(client, org.headers, data)
    assert resp.status_code == 422 and "boom" in resp.text
    assert await _kb_count(client, org.headers) == before

    assert (await install_zip(client, org.headers, data)).status_code == 201
    assert await _kb_count(client, org.headers) == before + 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change",
    [
        (b"turns: [\"How many days of leave?\"]", b"turns: [\"a\\0b\"]"),
        (b"rubric: {accuracy: \"1-5\"}", b"rubric: {d: 2024-01-01}"),
    ],
    ids=["nul-in-turn", "date-in-rubric"],
)
async def test_unstorable_manifest_is_422_and_leaves_no_knowledge_base(client: AsyncClient, change: tuple[bytes, bytes]):
    org = await create_org_with_agent(client)
    files = pack_files(uuid.uuid4().hex[:6])
    assert change[0] in files["apex.yaml"]
    files["apex.yaml"] = files["apex.yaml"].replace(*change)
    before = await _kb_count(client, org.headers)
    assert (await install_zip(client, org.headers, zipped(files))).status_code == 422
    assert await _kb_count(client, org.headers) == before


@pytest.mark.asyncio
async def test_existing_judge_name_is_409_and_nothing_is_written(client: AsyncClient):
    org = await create_org_with_agent(client)
    first = pack_files("one")
    assert (await install_zip(client, org.headers, zipped(first))).status_code == 201
    second = pack_files("two")
    second["apex.yaml"] = second["apex.yaml"].replace(b"pack-judge-two", b"pack-judge-one")
    before = await _kb_count(client, org.headers)
    resp = await install_zip(client, org.headers, zipped(second))
    assert resp.status_code == 409 and "pack-judge-one" in resp.text
    assert await _kb_count(client, org.headers) == before


@pytest.mark.asyncio
async def test_yaml_alias_bomb_is_422(client: AsyncClient):
    org = await create_org_with_agent(client)
    files = pack_files("bomb")
    files["apex.yaml"] = b"version: 1\nx: &a [1, 2]\nagent: {name: a, instructions: *a}\n"
    resp = await install_zip(client, org.headers, zipped(files))
    assert resp.status_code == 422 and ("alias" in resp.text.lower() or "anchor" in resp.text.lower())


@pytest.mark.asyncio
async def test_both_builtin_packs_install(client: AsyncClient, monkeypatch: pytest.MonkeyPatch):
    from apex.core.config import settings
    from apex.packs import load_pack

    repo_packs = Path(__file__).resolve().parents[4] / "packs"
    monkeypatch.setattr(settings, "packs_dir", str(repo_packs))
    org = await create_org_with_agent(client)
    names = ["hr-policy-assistant", "it-helpdesk"]
    expected = {n: load_pack(repo_packs / n) for n in names}
    assert [p["name"] for p in (await client.get("/api/v1/packs", headers=org.headers)).json()] == names

    for name in names:
        resp = await client.post(f"/api/v1/packs/{name}/install", headers=org.headers)
        assert resp.status_code == 201, resp.text
        pack = expected[name]
        assert resp.json()["documents"] == sum(len(f) for f in pack.knowledge.values()) > 0
        assert resp.json()["agent_name"] == pack.manifest.agent.name

    suites = (await client.get("/api/v1/evaluation/test-suites", headers=org.headers)).json()["items"]
    assert sum(len(s["saved_conversation_ids"]) for s in suites) == sum(
        len(s.cases) for p in expected.values() for s in p.manifest.suites
    ) > 0
    judges = (await client.get("/api/v1/evaluation/judge-configs", headers=org.headers)).json()["items"]
    assert sorted(j["name"] for j in judges) == sorted(p.manifest.judge.name for p in expected.values())
