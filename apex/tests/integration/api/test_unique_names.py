"""Agent and knowledge-base names are unique per organization; a clash is a 409, not a 500.

Requires DATABASE_URL env var (real Postgres). Skipped otherwise.
"""

from __future__ import annotations

import importlib.util
import os
import uuid
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from tests.integration.api.conftest import create_org_with_agent
from tests.integration.api.test_packs import install_zip, pack_files, zipped

pytestmark = [
    pytest.mark.skipif(not os.getenv("DATABASE_URL"), reason="DATABASE_URL not set — skipping integration tests"),
]

AGENTS = "/api/v1/agents"
KBS = "/api/v1/knowledge/knowledge-bases"


async def new_agent(client, org, name, expect=201):
    resp = await client.post(AGENTS, headers=org.headers, json={"name": name, "model_ref_id": org.model_ref_id})
    assert resp.status_code == expect, resp.text
    return resp


async def new_kb(client, org, name, expect=201):
    resp = await client.post(KBS, headers=org.headers, json={"name": name})
    assert resp.status_code == expect, resp.text
    return resp


@pytest.mark.asyncio
async def test_duplicate_agent_name_is_409(client: AsyncClient):
    org = await create_org_with_agent(client)
    name = f"dup-{uuid.uuid4().hex[:6]}"
    await new_agent(client, org, name)
    resp = await new_agent(client, org, name, expect=409)
    assert name in resp.json()["detail"]


@pytest.mark.asyncio
async def test_agent_rename_onto_existing_name_is_409(client: AsyncClient):
    org = await create_org_with_agent(client)
    name = f"taken-{uuid.uuid4().hex[:6]}"
    await new_agent(client, org, name)
    resp = await client.put(f"{AGENTS}/{org.agent_id}", headers=org.headers, json={"name": name})
    assert resp.status_code == 409, resp.text
    assert (await client.put(f"{AGENTS}/{org.agent_id}", headers=org.headers, json={"name": f"free-{name}"})).status_code == 200


@pytest.mark.asyncio
async def test_same_agent_and_kb_name_in_another_org_is_fine(client: AsyncClient):
    first = await create_org_with_agent(client)
    second = await create_org_with_agent(client)
    suffix = uuid.uuid4().hex[:6]
    await new_agent(client, first, f"shared-{suffix}")
    await new_agent(client, second, f"shared-{suffix}")
    await new_kb(client, first, f"shared-{suffix}")
    await new_kb(client, second, f"shared-{suffix}")


@pytest.mark.asyncio
async def test_duplicate_kb_name_and_rename_are_409(client: AsyncClient):
    org = await create_org_with_agent(client)
    suffix = uuid.uuid4().hex[:6]
    await new_kb(client, org, f"kb-a-{suffix}")
    await new_kb(client, org, f"kb-a-{suffix}", expect=409)
    other = (await new_kb(client, org, f"kb-b-{suffix}")).json()
    resp = await client.put(f"{KBS}/{other['id']}", headers=org.headers, json={"name": f"kb-a-{suffix}"})
    assert resp.status_code == 409, resp.text
    assert (await client.put(f"{KBS}/{other['id']}", headers=org.headers, json={"name": f"kb-c-{suffix}"})).status_code == 200


@pytest.mark.asyncio
async def test_draft_ship_and_restore_onto_taken_name_are_409(client: AsyncClient):
    org = await create_org_with_agent(client)
    original = (await client.get(f"{AGENTS}/{org.agent_id}", headers=org.headers)).json()["name"]
    renamed = f"renamed-{uuid.uuid4().hex[:6]}"
    assert (await client.put(f"{AGENTS}/{org.agent_id}", headers=org.headers, json={"name": renamed})).status_code == 200
    await new_agent(client, org, original)  # the old name is free again

    draft = f"{AGENTS}/{org.agent_id}/draft"
    body = {"model_ref_id": org.model_ref_id, "name": original}
    assert (await client.put(draft, headers=org.headers, json=body)).status_code == 200
    assert (await client.post(f"{draft}/ship", headers=org.headers, json={})).status_code == 409

    versions = (await client.get(f"{AGENTS}/{org.agent_id}/versions", headers=org.headers)).json()
    oldest = min(versions, key=lambda v: v["version_number"])["version_number"]
    resp = await client.post(f"{AGENTS}/{org.agent_id}/versions/{oldest}/restore", headers=org.headers)
    assert resp.status_code == 409, resp.text


@pytest.mark.asyncio
async def test_pack_install_losing_the_race_is_409_and_removes_its_knowledge_bases(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    """The pre-checks pass (as for two concurrent installs), the insert hits the constraint."""
    from apex.services.knowledge_service import KnowledgeService
    from apex.services.manifest_service import ManifestService

    org = await create_org_with_agent(client)
    suffix = uuid.uuid4().hex[:6]
    files = pack_files(suffix)
    data = zipped(files)
    assert (await install_zip(client, org.headers, data)).status_code == 201
    before = len((await client.get(KBS, headers=org.headers)).json())

    async def no_knowledge(self, org_id):
        return []

    async def no_preflight(self, org_id, manifest, new_knowledge):
        return None

    with monkeypatch.context() as m:
        m.setattr(KnowledgeService, "list_knowledge_bases", no_knowledge)
        m.setattr(ManifestService, "preflight_create", no_preflight)
        resp = await install_zip(client, org.headers, data)
    assert resp.status_code == 409, resp.text
    assert len((await client.get(KBS, headers=org.headers)).json()) == before

    # Agent clash alone (new knowledge base names): the knowledge bases created first are removed.
    renamed = files["apex.yaml"].replace(f"handbook-{suffix}".encode(), f"handbook2-{suffix}".encode())
    files2 = {k: v for k, v in files.items() if not k.startswith("knowledge/")}
    files2["apex.yaml"] = renamed
    files2[f"knowledge/handbook2-{suffix}/leave.md"] = b"Employees get 25 days of paid leave per year."
    with monkeypatch.context() as m:
        m.setattr(ManifestService, "preflight_create", no_preflight)
        resp = await install_zip(client, org.headers, zipped(files2))
    assert resp.status_code == 409, resp.text
    assert len((await client.get(KBS, headers=org.headers)).json()) == before


def _migration():
    path = next((Path(__file__).resolve().parents[3] / "migrations" / "versions").glob("a9d6f2c7e541_*.py"))
    spec = importlib.util.spec_from_file_location("unique_names_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.asyncio
async def test_migration_dedupe_renames_seeded_duplicates(client: AsyncClient):
    """Drop the constraints inside a transaction, seed duplicates, run the migration's dedupe,
    check names and that the constraints can be added again; the transaction is rolled back."""
    from apex.core.database import AsyncSessionLocal

    migration = _migration()
    org = await create_org_with_agent(client)
    async with AsyncSessionLocal() as session:
        try:
            name = (await session.execute(text("SELECT name FROM agents WHERE id = :i"), {"i": org.agent_id})).scalar_one()
            for table, constraint in migration.CONSTRAINTS.items():
                await session.execute(text(f"ALTER TABLE {table} DROP CONSTRAINT {constraint}"))
            await session.execute(text("""
                INSERT INTO knowledge_bases (id, name, slug, organization_id, meta_data)
                SELECT gen_random_uuid(), 'kb', 'kb' || n, a.organization_id, '{}' FROM agents a, generate_series(1, 2) n WHERE a.id = :i
            """), {"i": org.agent_id})
            await session.execute(text("""
                INSERT INTO agents (id, name, model_ref_id, organization_id, max_iterations, is_default, self_querying_enabled)
                SELECT gen_random_uuid(), :n, model_ref_id, organization_id, 10, false, false
                FROM agents a, generate_series(1, 2) WHERE a.id = :i
            """), {"n": name, "i": org.agent_id})
            await session.execute(text("""
                INSERT INTO agents (id, name, model_ref_id, organization_id, max_iterations, is_default, self_querying_enabled)
                SELECT gen_random_uuid(), :n, model_ref_id, organization_id, 10, false, false FROM agents a WHERE a.id = :i
            """), {"n": f"{name} (2)", "i": org.agent_id})

            await session.run_sync(lambda s: [migration.dedupe_names(s.connection(), t) for t in migration.CONSTRAINTS])

            agents = (await session.execute(text("SELECT name FROM agents WHERE organization_id = (SELECT organization_id FROM agents WHERE id = :i) ORDER BY name"), {"i": org.agent_id})).scalars().all()
            assert sorted(agents) == sorted([name, f"{name} (2)", f"{name} (3)", f"{name} (4)"])
            original = (await session.execute(text("SELECT name FROM agents WHERE id = :i"), {"i": org.agent_id})).scalar_one()
            assert original == name
            kbs = (await session.execute(text("SELECT name FROM knowledge_bases WHERE organization_id = (SELECT organization_id FROM agents WHERE id = :i)"), {"i": org.agent_id})).scalars().all()
            assert sorted(kbs) == ["kb", "kb (2)"]

            for table, constraint in migration.CONSTRAINTS.items():
                await session.execute(text(f"ALTER TABLE {table} ADD CONSTRAINT {constraint} UNIQUE (organization_id, name)"))
        finally:
            await session.rollback()


@pytest.mark.asyncio
async def test_after_dedupe_restore_and_ship_of_a_renamed_agent_succeed(client: AsyncClient):
    """Migration path: two agents share a name; after the dedupe the later one's old version
    snapshots and its saved draft (which still carry the old name) must restore and ship."""
    from apex.core.database import engine

    migration = _migration()
    constraint = migration.CONSTRAINTS["agents"]
    org = await create_org_with_agent(client)
    name = (await client.get(f"{AGENTS}/{org.agent_id}", headers=org.headers)).json()["name"]
    async with engine.begin() as conn:
        await conn.execute(text(f"ALTER TABLE agents DROP CONSTRAINT {constraint}"))
    try:
        twin = (await new_agent(client, org, name)).json()["id"]
        url = f"{AGENTS}/{twin}"
        assert (await client.put(url, headers=org.headers, json={"system_message": "edited"})).status_code == 200
        draft = {"model_ref_id": org.model_ref_id, "name": name, "system_message": "drafted"}
        assert (await client.put(f"{url}/draft", headers=org.headers, json=draft)).status_code == 200
        async with engine.begin() as conn:
            await conn.run_sync(lambda c: migration.dedupe_names(c, "agents"))
    finally:
        async with engine.begin() as conn:
            await conn.run_sync(lambda c: migration.dedupe_names(c, "agents"))
            await conn.execute(text(f"ALTER TABLE agents ADD CONSTRAINT {constraint} UNIQUE (organization_id, name)"))

    assert (await client.get(url, headers=org.headers)).json()["name"] == f"{name} (2)"
    assert (await client.get(f"{url}/draft", headers=org.headers)).json()["name"] == f"{name} (2)"
    shipped = await client.post(f"{url}/draft/ship", headers=org.headers, json={})
    assert shipped.status_code == 200, shipped.text
    versions = (await client.get(f"{url}/versions", headers=org.headers)).json()
    oldest = min(versions, key=lambda v: v["version_number"])
    assert oldest["config"]["name"] == f"{name} (2)"
    restored = await client.post(f"{url}/versions/{oldest['version_number']}/restore", headers=org.headers)
    assert restored.status_code == 200, restored.text
    assert restored.json()["name"] == f"{name} (2)"
