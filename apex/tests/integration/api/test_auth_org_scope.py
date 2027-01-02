"""Org-scoped auth routes act on the token's org, and SSO sessions stay in their org."""

import uuid
from datetime import datetime, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from apex.core.config import settings
from apex.core.security import create_access_token, decode_access_token
from tests.integration.api.conftest import register_and_login

PASSWORD = "Test1234!"


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _two_org_user(client: AsyncClient):
    """U is org_admin in its own org B and end_user in A (A is U's oldest membership)."""
    from apex.core.database import AsyncSessionLocal
    from apex.models.user import Organization, OrganizationMember, User

    sfx = uuid.uuid4().hex[:8]
    va = await register_and_login(client, f"va-{sfx}@test.example", PASSWORD, f"A-{sfx}")
    u_email = f"u-{sfx}@test.example"
    await register_and_login(client, u_email, PASSWORD, f"B-{sfx}")
    resp = await client.post("/api/v1/auth/invite", headers=_h(va), json={"email": u_email})
    assert resp.status_code == 201, resp.text
    # The invite is pending: U must accept it (as the signed-in user) before A is a membership.
    u_login = await client.post("/api/v1/auth/login", json={"email": u_email, "password": PASSWORD})
    assert u_login.status_code == 200, u_login.text
    u_token = u_login.json()["access_token"]
    pending = (await client.get("/api/v1/auth/invitations", headers=_h(u_token))).json()
    assert [p["org_name"] for p in pending] == [f"A-{sfx}"]
    accepted = await client.post(
        f"/api/v1/auth/invitations/{pending[0]['org_id']}/accept", headers=_h(u_token)
    )
    assert accepted.status_code == 200, accepted.text

    async with AsyncSessionLocal() as s:
        user = (await s.execute(select(User).where(User.email == u_email))).scalar_one()
        rows = (await s.execute(
            select(OrganizationMember, Organization)
            .join(Organization)
            .where(OrganizationMember.user_id == user.id)
        )).all()
        org_a = next(o for m, o in rows if o.name == f"A-{sfx}")
        org_b = next(o for m, o in rows if o.name == f"B-{sfx}")
        await s.execute(
            update(OrganizationMember)
            .where(OrganizationMember.user_id == user.id, OrganizationMember.organization_id == org_a.id)
            .values(created_at=datetime(2000, 1, 1, tzinfo=timezone.utc))
        )
        await s.commit()
        user_id = user.id
    login = await client.post("/api/v1/auth/login", json={"email": u_email, "password": PASSWORD})
    assert login.status_code == 200, login.text
    assert login.json()["user"]["current_org_id"] == str(org_a.id)  # oldest membership
    switched = await client.post(
        "/api/v1/auth/switch-org", headers=_h(login.json()["access_token"]), json={"org_id": str(org_b.id)}
    )
    assert switched.status_code == 200, switched.text
    return user_id, u_email, org_a, org_b, switched.json()["access_token"]


async def _members(org_id) -> set[str]:
    from apex.core.database import AsyncSessionLocal
    from apex.models.user import OrganizationMember, User

    async with AsyncSessionLocal() as s:
        rows = await s.execute(
            select(User.email)
            .join(OrganizationMember, OrganizationMember.user_id == User.id)
            .where(OrganizationMember.organization_id == org_id)
        )
        return {r[0] for r in rows}


@pytest.mark.asyncio
async def test_invite_with_org_b_token_acts_on_b_only(client: AsyncClient):
    _, _, org_a, org_b, token_b = await _two_org_user(client)
    invitee = f"new-{uuid.uuid4().hex[:8]}@test.example"

    resp = await client.post("/api/v1/auth/invite", headers=_h(token_b), json={"email": invitee})

    assert resp.status_code == 201, resp.text
    assert invitee in await _members(org_b.id)
    assert invitee not in await _members(org_a.id)


@pytest.mark.asyncio
async def test_sso_config_put_with_org_b_token_touches_b_only(client: AsyncClient, monkeypatch):
    from apex.core.database import AsyncSessionLocal
    from apex.repositories.sso_repository import SsoConfigRepository

    monkeypatch.setattr(settings, "apex_features", "sso")
    _, _, org_a, org_b, token_b = await _two_org_user(client)

    resp = await client.put(
        "/api/v1/auth/sso",
        headers=_h(token_b),
        json={"provider": "generic_saml", "metadata_xml": "<x/>", "enabled": False},
    )

    assert resp.status_code == 200, resp.text
    assert resp.json()["organization_id"] == str(org_b.id)
    async with AsyncSessionLocal() as s:
        assert await SsoConfigRepository(s).get_by_org(org_a.id) is None
    assert (await client.get("/api/v1/auth/sso", headers=_h(token_b))).json()["organization_id"] == str(org_b.id)


@pytest.mark.asyncio
async def test_me_reports_the_token_org(client: AsyncClient):
    _, _, org_a, org_b, token_b = await _two_org_user(client)

    me = (await client.get("/api/v1/auth/me", headers=_h(token_b))).json()

    assert me["current_org_id"] == str(org_b.id)
    assert me["current_role"] == "org_admin"
    assert {o["id"] for o in me["organizations"]} == {str(org_a.id), str(org_b.id)}


def _sso_token(user_id, email, org) -> str:
    return create_access_token(
        user_id=user_id,
        email=email,
        name=None,
        is_super_admin=False,
        org_id=org.id,
        org_role="end_user",
        permissions=[],
        orgs=[{"id": str(org.id), "name": org.name, "role": "end_user"}],
        sso=True,
    )


@pytest.mark.asyncio
async def test_sso_token_is_confined_in_me_and_switch_org(client: AsyncClient):
    user_id, email, org_a, org_b, _ = await _two_org_user(client)
    token = _sso_token(user_id, email, org_a)

    me = (await client.get("/api/v1/auth/me", headers=_h(token))).json()
    assert me["current_org_id"] == str(org_a.id)
    assert [o["id"] for o in me["organizations"]] == [str(org_a.id)]

    refused = await client.post("/api/v1/auth/switch-org", headers=_h(token), json={"org_id": str(org_b.id)})
    assert refused.status_code == 403

    same = await client.post("/api/v1/auth/switch-org", headers=_h(token), json={"org_id": str(org_a.id)})
    assert same.status_code == 200, same.text
    claims = decode_access_token(same.json()["access_token"])
    assert claims.sso is True and [o["id"] for o in claims.orgs] == [str(org_a.id)]
