"""SSO account linking and assertion replay through the real AuthService and repositories."""

import os
import secrets
from uuid import UUID, uuid4

import fakeredis.aioredis as fakeredis
import pytest
import pytest_asyncio

from apex.core.exceptions import AuthenticationError, ForbiddenError
from apex.core.security import decode_access_token

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)


class FakeHandler:
    def extract_name(self, assertion, cfg):
        return "Asserted Name"

    def extract_role(self, assertion, cfg):
        return "end_user"


class Assertion:
    def __init__(self, email, assertion_id=None):
        self.name_id = email
        self.email = email
        self.attributes = {}
        self.assertion_id = assertion_id


@pytest_asyncio.fixture
async def db():
    from apex.core.database import AsyncSessionLocal, engine

    async with AsyncSessionLocal() as session:
        yield session
    await engine.dispose()


def _service(db, redis):
    from apex.repositories.role_repository import RoleRepository
    from apex.repositories.sso_repository import SsoConfigRepository
    from apex.repositories.user_repository import MembershipRepository, UserRepository
    from apex.services.auth_service import AuthService
    from apex.services.auth_tokens import AssertionReplayGuard, LoginThrottle, RefreshTokenStore
    from apex.services.role_service import RoleService

    return AuthService(
        session=db,
        users=UserRepository(db),
        memberships=MembershipRepository(db),
        sso_configs=SsoConfigRepository(db),
        role_repo=RoleRepository(db),
        role_service=RoleService(db),
        refresh_tokens=RefreshTokenStore(redis),
        throttle=LoginThrottle(redis),
        allow_signup=True,
        assertion_replay=AssertionReplayGuard(redis),
    )


async def _org(db, name):
    from apex.models.sso import SsoConfig
    from apex.models.user import Organization

    org = Organization(name=name, slug=f"{name}-{uuid4().hex[:8]}", subscription_tier="free")
    db.add(org)
    await db.flush()
    cfg = SsoConfig(
        organization_id=org.id,
        provider="generic_saml",
        metadata_xml="<x/>",
        entity_id="e",
        acs_url="a",
        enabled=True,
    )
    db.add(cfg)
    await db.flush()
    return org, cfg


async def _user(db, email, org=None, *, active=True, invite_token=None, member_active=True):
    from apex.core.security import get_password_hash
    from apex.models.user import OrganizationMember, User

    user = User(
        email=email,
        name="Existing",
        password_hash=get_password_hash(secrets.token_urlsafe(8)),
        is_active=active,
        is_super_admin=False,
        invite_token=invite_token,
    )
    db.add(user)
    await db.flush()
    if org:
        db.add(
            OrganizationMember(
                user_id=user.id, organization_id=org.id, role="org_admin", is_active=member_active
            )
        )
        await db.flush()
    await db.commit()
    return user


async def _members(db, user_id):
    from apex.repositories.user_repository import MembershipRepository

    return {m.organization_id for m, _ in await MembershipRepository(db).list_active(user_id)}


@pytest.mark.asyncio
async def test_existing_user_of_another_org_is_refused_and_not_linked(db):
    victim_org, _ = await _org(db, "victim")
    attacker_org, attacker_cfg = await _org(db, "attacker")
    email = f"victim-{uuid4().hex[:6]}@example.com"
    victim = await _user(db, email, victim_org)
    service = _service(db, fakeredis.FakeRedis())

    with pytest.raises(ForbiddenError):
        await service.sso_login(attacker_cfg, Assertion(email), FakeHandler())

    assert await _members(db, victim.id) == {victim_org.id}


@pytest.mark.asyncio
async def test_email_case_in_domain_is_normalised_before_lookup(db):
    victim_org, _ = await _org(db, "victim")
    _, attacker_cfg = await _org(db, "attacker")
    local = f"v-{uuid4().hex[:6]}"
    victim = await _user(db, f"{local}@example.com", victim_org)
    service = _service(db, fakeredis.FakeRedis())

    with pytest.raises(ForbiddenError):
        await service.sso_login(attacker_cfg, Assertion(f"{local}@EXAMPLE.com"), FakeHandler())
    assert await _members(db, victim.id) == {victim_org.id}


@pytest.mark.asyncio
async def test_existing_member_logs_in_and_session_is_confined_to_the_sso_org(db):
    other_org, _ = await _org(db, "other")
    sso_org, cfg = await _org(db, "acme")
    email = f"m-{uuid4().hex[:6]}@example.com"
    user = await _user(db, email, sso_org)
    from apex.models.user import OrganizationMember

    db.add(OrganizationMember(user_id=user.id, organization_id=other_org.id, role="org_admin", is_active=True))
    await db.commit()
    service = _service(db, fakeredis.FakeRedis())

    session = await service.sso_login(cfg, Assertion(email), FakeHandler())

    assert session.organization.id == sso_org.id
    assert [o["id"] for o in session.orgs] == [str(sso_org.id)]
    claims = decode_access_token(session.access_token)
    assert claims.sso is True and [o["id"] for o in claims.orgs] == [str(sso_org.id)]

    with pytest.raises(ForbiddenError):
        await service.switch_org(user, str(other_org.id), confined_to=UUID(claims.org_id))
    again = await service.switch_org(user, str(sso_org.id), confined_to=UUID(claims.org_id))
    assert [o["id"] for o in again.orgs] == [str(sso_org.id)]

    refreshed = await service.refresh(session.refresh_token)
    assert [o["id"] for o in refreshed.orgs] == [str(sso_org.id)]
    assert decode_access_token(refreshed.access_token).sso is True


@pytest.mark.asyncio
async def test_password_session_still_switches_between_orgs(db):
    org_a, _ = await _org(db, "a")
    org_b, _ = await _org(db, "b")
    user = await _user(db, f"pw-{uuid4().hex[:6]}@example.com", org_a)
    from apex.models.user import OrganizationMember

    db.add(OrganizationMember(user_id=user.id, organization_id=org_b.id, role="end_user", is_active=True))
    await db.commit()

    switched = await _service(db, fakeredis.FakeRedis()).switch_org(user, str(org_b.id))
    assert {o["id"] for o in switched.orgs} == {str(org_a.id), str(org_b.id)}
    assert decode_access_token(switched.access_token).sso is False


@pytest.mark.asyncio
async def test_new_email_creates_sso_only_user_with_single_membership(db):
    org, cfg = await _org(db, "acme")
    email = f"new-{uuid4().hex[:6]}@example.com"
    service = _service(db, fakeredis.FakeRedis())

    session = await service.sso_login(cfg, Assertion(email), FakeHandler())

    assert session.user.email == email
    assert await _members(db, session.user.id) == {org.id}
    assert [o["id"] for o in session.orgs] == [str(org.id)]
    with pytest.raises(AuthenticationError):
        await service.login(email, "anything-at-all")


@pytest.mark.asyncio
async def test_pending_invite_is_accepted_through_sso(db):
    org, cfg = await _org(db, "acme")
    email = f"inv-{uuid4().hex[:6]}@example.com"
    invitee = await _user(db, email, org, active=False, invite_token=secrets.token_urlsafe(16))
    service = _service(db, fakeredis.FakeRedis())

    session = await service.sso_login(cfg, Assertion(email), FakeHandler())

    await db.refresh(invitee)
    assert invitee.is_active is True and invitee.invite_token is None
    assert session.organization.id == org.id


@pytest.mark.asyncio
async def test_invite_to_another_org_does_not_open_this_org(db):
    invited_org, _ = await _org(db, "invited")
    _, cfg = await _org(db, "acme")
    email = f"inv-{uuid4().hex[:6]}@example.com"
    invitee = await _user(db, email, invited_org, active=False, invite_token=secrets.token_urlsafe(16))

    with pytest.raises(ForbiddenError):
        await _service(db, fakeredis.FakeRedis()).sso_login(cfg, Assertion(email), FakeHandler())
    await db.refresh(invitee)
    assert invitee.is_active is False and invitee.invite_token is not None


@pytest.mark.asyncio
async def test_deactivated_member_cannot_sign_in_through_sso(db):
    org, cfg = await _org(db, "acme")
    email = f"off-{uuid4().hex[:6]}@example.com"
    await _user(db, email, org, member_active=False)

    with pytest.raises(ForbiddenError):
        await _service(db, fakeredis.FakeRedis()).sso_login(cfg, Assertion(email), FakeHandler())


@pytest.mark.asyncio
async def test_replayed_assertion_id_is_refused(db):
    org, cfg = await _org(db, "acme")
    email = f"rp-{uuid4().hex[:6]}@example.com"
    await _user(db, email, org)
    service = _service(db, fakeredis.FakeRedis())
    assertion_id = f"_{uuid4().hex}"

    await service.sso_login(cfg, Assertion(email, assertion_id), FakeHandler())
    with pytest.raises(AuthenticationError):
        await service.sso_login(cfg, Assertion(email, assertion_id), FakeHandler())


@pytest.mark.asyncio
async def test_same_assertion_id_is_tracked_per_org(db):
    org_a, cfg_a = await _org(db, "a")
    org_b, cfg_b = await _org(db, "b")
    email = f"rp-{uuid4().hex[:6]}@example.com"
    service = _service(db, fakeredis.FakeRedis())
    assertion_id = f"_{uuid4().hex}"

    await service.sso_login(cfg_a, Assertion(email, assertion_id), FakeHandler())
    with pytest.raises(ForbiddenError):
        await service.sso_login(cfg_b, Assertion(email, assertion_id), FakeHandler())
