"""SSO account linking and assertion replay through the real AuthService and repositories."""

import os
import secrets
from uuid import uuid4

import fakeredis.aioredis as fakeredis
import pytest
import pytest_asyncio
from sqlalchemy import delete, select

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
    )
    db.add(user)
    await db.flush()
    if org:
        db.add(
            OrganizationMember(
                user_id=user.id,
                organization_id=org.id,
                role="org_admin",
                is_active=member_active and not invite_token,
                pending=bool(invite_token),
                invite_token=invite_token,
            )
        )
        await db.flush()
    await db.commit()
    return user


async def _member_row(db, user_id, org_id):
    from apex.models.user import OrganizationMember

    await db.commit()
    return (await db.execute(
        select(OrganizationMember).where(
            OrganizationMember.user_id == user_id, OrganizationMember.organization_id == org_id
        )
    )).scalar_one()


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
async def test_sole_member_signs_in_and_session_is_confined_to_the_sso_org(db):
    sso_org, cfg = await _org(db, "acme")
    email = f"m-{uuid4().hex[:6]}@example.com"
    user = await _user(db, email, sso_org)
    service = _service(db, fakeredis.FakeRedis())

    session = await service.sso_login(cfg, Assertion(email), FakeHandler())

    assert session.organization.id == sso_org.id
    assert [o["id"] for o in session.orgs] == [str(sso_org.id)]
    claims = decode_access_token(session.access_token)
    assert claims.sso is True and [o["id"] for o in claims.orgs] == [str(sso_org.id)]
    refreshed = await service.refresh(session.refresh_token)
    assert [o["id"] for o in refreshed.orgs] == [str(sso_org.id)]
    assert decode_access_token(refreshed.access_token).sso is True
    assert user.id == session.user.id


@pytest.mark.asyncio
async def test_confined_switch_org_refuses_other_orgs(db):
    from apex.models.user import OrganizationMember

    sso_org, _ = await _org(db, "acme")
    other_org, _ = await _org(db, "other")
    user = await _user(db, f"two-{uuid4().hex[:6]}@example.com", sso_org)
    db.add(OrganizationMember(user_id=user.id, organization_id=other_org.id, role="org_admin", is_active=True))
    await db.commit()
    service = _service(db, fakeredis.FakeRedis())

    with pytest.raises(ForbiddenError):
        await service.switch_org(user, str(other_org.id), confined_to=sso_org.id)
    again = await service.switch_org(user, str(sso_org.id), confined_to=sso_org.id)
    assert [o["id"] for o in again.orgs] == [str(sso_org.id)]


@pytest.mark.asyncio
async def test_invite_of_an_account_in_an_sso_org_is_refused(db):
    """Org B cannot add a victim who belongs to org A (which has SSO) to B at all."""
    from apex.core.exceptions import ValidationError

    org_a, _ = await _org(db, "victim")
    org_b, _ = await _org(db, "attacker")
    admin_b = await _user(db, f"adm-{uuid4().hex[:6]}@example.com", org_b)
    email = f"victim-{uuid4().hex[:6]}@example.com"
    victim = await _user(db, email, org_a)

    with pytest.raises(ValidationError):
        await _service(db, fakeredis.FakeRedis()).invite(admin_b, org_b.id, email, None)
    assert await _members(db, victim.id) == {org_a.id}


@pytest.mark.asyncio
async def test_invite_then_sso_is_refused(db):
    """Victim's org A has no SSO, so invite() adds them to B; asserting their email through B's
    own IdP is then refused by the one-org rule and the victim is unchanged."""
    from apex.models.user import OrganizationMember

    org_a, cfg_a = await _org(db, "victim")
    org_b, cfg_b = await _org(db, "attacker")
    await db.delete(cfg_a)
    await db.commit()
    admin_b = await _user(db, f"adm-{uuid4().hex[:6]}@example.com", org_b)
    email = f"victim-{uuid4().hex[:6]}@example.com"
    victim = await _user(db, email, org_a)
    service = _service(db, fakeredis.FakeRedis())

    result, _ = await service.invite(admin_b, org_b.id, email, None)
    assert result.invite_token is None  # existing user: a pending invitation, not a membership
    with pytest.raises(ForbiddenError):
        await service.sso_login(cfg_b, Assertion(email), FakeHandler())

    await db.refresh(victim)
    assert victim.name == "Existing"
    assert await _members(db, victim.id) == {org_a.id}
    role = (await db.execute(
        select(OrganizationMember.role).where(
            OrganizationMember.user_id == victim.id, OrganizationMember.organization_id == org_b.id
        )
    )).scalar_one()
    assert role == "end_user"


@pytest.mark.asyncio
async def test_super_admin_is_refused(db):
    org, cfg = await _org(db, "acme")
    email = f"sa-{uuid4().hex[:6]}@example.com"
    user = await _user(db, email, org)
    user.is_super_admin = True
    await db.commit()

    with pytest.raises(ForbiddenError):
        await _service(db, fakeredis.FakeRedis()).sso_login(cfg, Assertion(email), FakeHandler())


@pytest.mark.asyncio
async def test_local_part_case_matches_the_existing_account(db):
    org_a, _ = await _org(db, "victim")
    _, cfg = await _org(db, "attacker")
    local = f"vic.tim-{uuid4().hex[:6]}"
    victim = await _user(db, f"{local.title()}@example.com", org_a)

    with pytest.raises(ForbiddenError):
        await _service(db, fakeredis.FakeRedis()).sso_login(
            cfg, Assertion(f"{local}@example.com"), FakeHandler()
        )
    assert await _members(db, victim.id) == {org_a.id}


@pytest.mark.asyncio
async def test_case_duplicate_accounts_are_refused(db):
    org, cfg = await _org(db, "acme")
    local = f"dup-{uuid4().hex[:6]}"
    await _user(db, f"{local}@example.com", org)
    await _user(db, f"{local.upper()}@example.com", org)

    with pytest.raises(ForbiddenError):
        await _service(db, fakeredis.FakeRedis()).sso_login(
            cfg, Assertion(f"{local}@example.com"), FakeHandler()
        )


@pytest.mark.asyncio
async def test_invite_matches_existing_email_case_insensitively(db):
    org, _ = await _org(db, "acme")
    admin = await _user(db, f"adm-{uuid4().hex[:6]}@example.com", org)
    local = f"Mixed.Case-{uuid4().hex[:6]}"
    await _user(db, f"{local}@example.com", org)

    from apex.core.exceptions import ValidationError

    with pytest.raises(ValidationError):  # already a member, found despite the different case
        await _service(db, fakeredis.FakeRedis()).invite(admin, org.id, f"{local.lower()}@example.com", None)


@pytest.mark.asyncio
async def test_replay_key_expires_with_not_on_or_after(db):
    import time

    org, cfg = await _org(db, "acme")
    email = f"ttl-{uuid4().hex[:6]}@example.com"
    await _user(db, email, org)
    redis = fakeredis.FakeRedis()
    assertion = Assertion(email, f"_{uuid4().hex}")
    assertion.not_on_or_after = time.time() + 120

    await _service(db, redis).sso_login(cfg, assertion, FakeHandler())

    (key,) = [k async for k in redis.scan_iter("saml_assertion:*")]
    assert 0 < await redis.ttl(key) <= 120 + 300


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
    member = await _member_row(db, invitee.id, org.id)
    assert invitee.is_active is True and member.is_active and not member.pending
    assert member.invite_token is None
    assert session.organization.id == org.id


@pytest.mark.asyncio
async def test_invite_to_another_org_does_not_open_this_org_and_its_link_is_voided(db):
    invited_org, _ = await _org(db, "invited")
    _, cfg = await _org(db, "acme")
    email = f"inv-{uuid4().hex[:6]}@example.com"
    invitee = await _user(db, email, invited_org, active=False, invite_token=secrets.token_urlsafe(16))

    session = await _service(db, fakeredis.FakeRedis()).sso_login(cfg, Assertion(email), FakeHandler())
    # A never-activated account is claimed by the first proven owner; the other org's invitation
    # is deleted (see test_invite_consent.py for the full claim rules).
    await db.refresh(invitee)
    from sqlalchemy.exc import NoResultFound

    with pytest.raises(NoResultFound):  # the other org's invitation is deleted by the claim
        await _member_row(db, invitee.id, invited_org.id)
    assert invitee.is_active is True
    assert session.organization.id != invited_org.id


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
    with pytest.raises(ForbiddenError):  # not replay (other org's key space): linking refusal
        await service.sso_login(cfg_b, Assertion(email, assertion_id), FakeHandler())


@pytest.mark.asyncio
async def test_register_refuses_a_case_variant_of_an_existing_email(db):
    from apex.core.exceptions import ValidationError

    org, _ = await _org(db, "acme")
    local = f"Reg.User-{uuid4().hex[:6]}"
    await _user(db, f"{local}@example.com", org)

    with pytest.raises(ValidationError, match="Email already registered"):
        await _service(db, fakeredis.FakeRedis()).register(
            f"{local.lower()}@example.com", None, "Test1234!", None
        )


@pytest.mark.asyncio
async def test_invite_refuses_an_account_that_belongs_to_an_sso_org(db):
    from apex.core.exceptions import ValidationError
    from apex.models.sso import SsoConfig

    sso_org, _ = await _org(db, "sso")
    plain_org, _ = await _org(db, "plain")
    await db.execute(delete(SsoConfig).where(SsoConfig.organization_id == plain_org.id))
    await db.commit()
    admin = await _user(db, f"adm-{uuid4().hex[:6]}@example.com", plain_org)
    email = f"sso-{uuid4().hex[:6]}@example.com"
    sso_user = await _user(db, email, sso_org)

    with pytest.raises(ValidationError):
        await _service(db, fakeredis.FakeRedis()).invite(admin, plain_org.id, email, None)
    assert await _members(db, sso_user.id) == {sso_org.id}


@pytest.mark.asyncio
async def test_invite_of_an_account_of_orgs_without_sso_waits_for_acceptance(db):
    from apex.models.sso import SsoConfig

    org_a, _ = await _org(db, "a")
    org_b, _ = await _org(db, "b")
    await db.execute(delete(SsoConfig).where(SsoConfig.organization_id.in_([org_a.id, org_b.id])))
    await db.commit()
    admin = await _user(db, f"adm-{uuid4().hex[:6]}@example.com", org_b)
    email = f"p-{uuid4().hex[:6]}@example.com"
    user = await _user(db, email, org_a)

    result, _ = await _service(db, fakeredis.FakeRedis()).invite(admin, org_b.id, email, None)

    assert result.invite_token is None
    assert await _members(db, user.id) == {org_a.id}
    await _service(db, fakeredis.FakeRedis()).accept_invitation(user, org_b.id)
    assert await _members(db, user.id) == {org_a.id, org_b.id}


@pytest.mark.asyncio
async def test_attacker_sso_config_cannot_block_later_invites_of_a_non_sso_user(db):
    org_plain, cfg_plain = await _org(db, "plain")
    org_attacker, _ = await _org(db, "attacker")  # has an SSO config
    org_third, cfg_third = await _org(db, "third")
    await db.delete(cfg_plain)
    await db.delete(cfg_third)
    await db.commit()
    admin_attacker = await _user(db, f"adm-{uuid4().hex[:6]}@example.com", org_attacker)
    admin_third = await _user(db, f"adm3-{uuid4().hex[:6]}@example.com", org_third)
    email = f"v-{uuid4().hex[:6]}@example.com"
    victim = await _user(db, email, org_plain)
    service = _service(db, fakeredis.FakeRedis())

    await service.invite(admin_attacker, org_attacker.id, email, None)
    await service.invite(admin_third, org_third.id, email, None)

    assert await _members(db, victim.id) == {org_plain.id}
    for org in (org_attacker, org_third):
        await service.accept_invitation(victim, org.id)
    assert await _members(db, victim.id) == {org_plain.id, org_attacker.id, org_third.id}
