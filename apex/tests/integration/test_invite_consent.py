"""Consent-based invitations and force_sso, through the real AuthService and repositories."""

import os
import secrets
from uuid import uuid4

import fakeredis.aioredis as fakeredis
import pytest
import pytest_asyncio
from sqlalchemy import select

from apex.core.exceptions import ForbiddenError, NotFoundError, ValidationError
from apex.core.security import get_password_hash

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)

PASSWORD = "Correct-horse-9"


class FakeHandler:
    def extract_name(self, assertion, cfg):
        return None

    def extract_role(self, assertion, cfg):
        return "end_user"


class Assertion:
    def __init__(self, email):
        self.name_id = email
        self.email = email
        self.attributes = {}
        self.assertion_id = None


@pytest_asyncio.fixture
async def db():
    from apex.core.database import AsyncSessionLocal, engine

    async with AsyncSessionLocal() as session:
        yield session
    await engine.dispose()


def _service(db, redis=None):
    from apex.repositories.role_repository import RoleRepository
    from apex.repositories.sso_repository import SsoConfigRepository
    from apex.repositories.user_repository import MembershipRepository, UserRepository
    from apex.services.auth_service import AuthService
    from apex.services.auth_tokens import AssertionReplayGuard, LoginThrottle, RefreshTokenStore
    from apex.services.role_service import RoleService

    redis = redis or fakeredis.FakeRedis()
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


async def _org(db, name, *, sso=False, force=False):
    from apex.models.sso import SsoConfig
    from apex.models.user import Organization

    org = Organization(name=name, slug=f"{name}-{uuid4().hex[:8]}", subscription_tier="free")
    db.add(org)
    await db.flush()
    if sso or force:
        db.add(
            SsoConfig(
                organization_id=org.id, provider="generic_saml", metadata_xml="<x/>",
                entity_id="e", acs_url="a", enabled=True, force_sso=force,
            )
        )
        await db.flush()
    await db.commit()
    return org


async def _user(db, org=None, *, prefix="u", role="org_admin", active=True):
    from apex.models.user import OrganizationMember, User

    user = User(
        email=f"{prefix}-{uuid4().hex[:8]}@example.com",
        name="U",
        password_hash=get_password_hash(PASSWORD),
        is_active=active,
        is_super_admin=False,
    )
    db.add(user)
    await db.flush()
    if org:
        db.add(OrganizationMember(user_id=user.id, organization_id=org.id, role=role, is_active=True))
    await db.commit()
    return user


async def _row(db, user_id, org_id):
    from apex.models.user import OrganizationMember

    await db.commit()
    return (await db.execute(
        select(OrganizationMember).where(
            OrganizationMember.user_id == user_id, OrganizationMember.organization_id == org_id
        )
    )).scalar_one_or_none()


async def _active(db, user_id):
    from apex.repositories.user_repository import MembershipRepository

    return {m.organization_id for m, _ in await MembershipRepository(db).list_active(user_id)}


# --- existing account: pending until accepted ------------------------------------------------

@pytest.mark.asyncio
async def test_invited_existing_user_is_not_a_member_until_they_accept(db):
    org_a, org_b = await _org(db, "a"), await _org(db, "b")
    admin_b = await _user(db, org_b, prefix="adm")
    victim = await _user(db, org_a, prefix="v")
    service = _service(db)

    result, _ = await service.invite(admin_b, org_b.id, victim.email, None)

    assert result.invite_token is None
    assert await _active(db, victim.id) == {org_a.id}
    assert [o.id for _, o in await service.pending_invitations(victim)] == [org_b.id]
    login = await service.login(victim.email, PASSWORD)
    assert [o["id"] for o in login.orgs] == [str(org_a.id)]
    with pytest.raises(ForbiddenError):
        await service.switch_org(victim, str(org_b.id))
    _, listed, _ = await service.profile(victim, org_a.id)
    assert [o.id for _, o in listed] == [org_a.id]

    await service.accept_invitation(victim, org_b.id)

    assert await _active(db, victim.id) == {org_a.id, org_b.id}
    assert await service.pending_invitations(victim) == []
    switched = await service.switch_org(victim, str(org_b.id))
    assert switched.organization.id == org_b.id


@pytest.mark.asyncio
async def test_decline_removes_the_invitation_and_allows_a_new_one(db):
    org_a, org_b = await _org(db, "a"), await _org(db, "b")
    admin_b = await _user(db, org_b, prefix="adm")
    victim = await _user(db, org_a, prefix="v")
    service = _service(db)
    await service.invite(admin_b, org_b.id, victim.email, None)

    await service.decline_invitation(victim, org_b.id)

    assert await _row(db, victim.id, org_b.id) is None
    with pytest.raises(NotFoundError):
        await service.decline_invitation(victim, org_b.id)
    await service.invite(admin_b, org_b.id, victim.email, None)


@pytest.mark.asyncio
async def test_only_the_addressee_can_act_on_an_invitation(db):
    org_a, org_b = await _org(db, "a"), await _org(db, "b")
    admin_b = await _user(db, org_b, prefix="adm")
    victim = await _user(db, org_a, prefix="v")
    bystander = await _user(db, prefix="by")
    service = _service(db)
    await service.invite(admin_b, org_b.id, victim.email, None)

    with pytest.raises(NotFoundError):
        await service.accept_invitation(bystander, org_b.id)
    with pytest.raises(NotFoundError):
        await service.decline_invitation(bystander, org_b.id)
    with pytest.raises(NotFoundError):  # the inviting admin cannot accept for the victim either
        await service.accept_invitation(admin_b, org_b.id)
    assert (await _row(db, victim.id, org_b.id)).pending


@pytest.mark.asyncio
async def test_accepting_into_a_second_org_is_refused_for_an_sso_account(db):
    sso_org, other = await _org(db, "sso", sso=True), await _org(db, "other")
    admin = await _user(db, other, prefix="adm")
    member = await _user(db, sso_org, prefix="m")
    service = _service(db)
    from apex.models.user import OrganizationMember

    db.add(OrganizationMember(
        user_id=member.id, organization_id=other.id, role="end_user", is_active=False, pending=True
    ))
    await db.commit()

    with pytest.raises(ValidationError):
        await service.accept_invitation(member, other.id)
    assert await _active(db, member.id) == {sso_org.id}


# --- new address: the link activates only its own invitation ----------------------------------

@pytest.mark.asyncio
async def test_link_activates_only_its_own_invitation_and_later_invites_stay_pending(db):
    org_a, org_c = await _org(db, "a"), await _org(db, "c")
    admin_a = await _user(db, org_a, prefix="adma")
    admin_c = await _user(db, org_c, prefix="admc")
    email = f"new-{uuid4().hex[:8]}@example.com"
    service = _service(db)

    result, _ = await service.invite(admin_a, org_a.id, email, None)
    assert result.invite_token
    invitee_id = result.user_id
    assert await _active(db, invitee_id) == set()
    with pytest.raises(ForbiddenError):
        await service.login(email, PASSWORD)

    await service.invite(admin_c, org_c.id, email, None)  # same address, second org, before activation
    session = await service.accept_invite(result.invite_token, PASSWORD)

    assert [o["id"] for o in session.orgs] == [str(org_a.id)]
    assert await _active(db, invitee_id) == {org_a.id}
    assert (await _row(db, invitee_id, org_c.id)).pending
    with pytest.raises(ValidationError):  # single use
        await service.accept_invite(result.invite_token, "Another-pass-1")

    org_d = await _org(db, "d")
    admin_d = await _user(db, org_d, prefix="admd")
    await service.invite(admin_d, org_d.id, email, None)
    login = await service.login(email, PASSWORD)
    assert [o["id"] for o in login.orgs] == [str(org_a.id)]


@pytest.mark.asyncio
async def test_link_token_never_resets_the_password_of_an_active_account(db):
    from apex.models.user import OrganizationMember

    org = await _org(db, "a")
    user = await _user(db, prefix="act")
    db.add(OrganizationMember(
        user_id=user.id, organization_id=org.id, role="end_user", is_active=False,
        pending=True, invite_token="stale-token",
    ))
    await db.commit()

    with pytest.raises(ValidationError):
        await _service(db).accept_invite("stale-token", "Attacker-pass-1")
    await db.refresh(user)
    from apex.core.security import verify_password
    assert verify_password(PASSWORD, user.password_hash)


# --- SSO interplay --------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pending_invites_do_not_lock_an_sso_user_out(db):
    from apex.models.sso import SsoConfig
    from apex.models.user import OrganizationMember

    sso_org, outsider_org = await _org(db, "sso", sso=True), await _org(db, "out")
    user = await _user(db, sso_org, prefix="m")
    db.add(OrganizationMember(
        user_id=user.id, organization_id=outsider_org.id, role="end_user", is_active=False, pending=True
    ))
    await db.commit()
    cfg = (await db.execute(select(SsoConfig).where(SsoConfig.organization_id == sso_org.id))).scalar_one()

    session = await _service(db).sso_login(cfg, Assertion(user.email), FakeHandler())

    assert session.organization.id == sso_org.id


@pytest.mark.asyncio
async def test_outsider_invite_of_an_sso_account_is_refused(db):
    sso_org, other = await _org(db, "sso", sso=True), await _org(db, "other")
    admin = await _user(db, other, prefix="adm")
    member = await _user(db, sso_org, prefix="m")

    with pytest.raises(ValidationError):
        await _service(db).invite(admin, other.id, member.email, None)
    assert await _row(db, member.id, other.id) is None


# --- force_sso ------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_password_login_skips_a_forced_org_even_when_it_is_the_oldest(db):
    forced, plain = await _org(db, "forced", force=True), await _org(db, "plain")
    from apex.models.user import OrganizationMember

    user = await _user(db, forced, prefix="both")
    db.add(OrganizationMember(user_id=user.id, organization_id=plain.id, role="org_admin", is_active=True))
    await db.commit()
    service = _service(db)

    session = await service.login(user.email, PASSWORD)

    assert session.organization.id == plain.id
    assert [o["id"] for o in session.orgs] == [str(plain.id)]
    with pytest.raises(ForbiddenError):
        await service.switch_org(user, str(forced.id))
    _, listed, _ = await service.profile(user, plain.id)
    assert [o.id for _, o in listed] == [plain.id]
    refreshed = await service.refresh(session.refresh_token)
    assert [o["id"] for o in refreshed.orgs] == [str(plain.id)]


@pytest.mark.asyncio
async def test_password_login_refuses_when_every_org_forces_sso(db):
    forced = await _org(db, "forced", force=True)
    user = await _user(db, forced, prefix="only")

    with pytest.raises(ForbiddenError, match="requires SSO|Single sign-on"):
        await _service(db).login(user.email, PASSWORD)


@pytest.mark.asyncio
async def test_refresh_refuses_a_password_session_of_an_org_that_now_forces_sso(db):
    from apex.models.sso import SsoConfig

    org = await _org(db, "late", sso=True)
    user = await _user(db, org, prefix="late")
    service = _service(db)
    session = await service.login(user.email, PASSWORD)  # SSO configured but not forced yet

    cfg = (await db.execute(select(SsoConfig).where(SsoConfig.organization_id == org.id))).scalar_one()
    cfg.force_sso = True
    await db.commit()

    with pytest.raises(ForbiddenError):
        await service.refresh(session.refresh_token)


@pytest.mark.asyncio
async def test_sso_session_still_enters_its_forced_org(db):
    from apex.models.sso import SsoConfig

    org = await _org(db, "forced", force=True)
    user = await _user(db, org, prefix="sso")
    cfg = (await db.execute(select(SsoConfig).where(SsoConfig.organization_id == org.id))).scalar_one()
    service = _service(db)

    session = await service.sso_login(cfg, Assertion(user.email), FakeHandler())
    again = await service.switch_org(user, str(org.id), confined_to=org.id)
    refreshed = await service.refresh(session.refresh_token)

    assert again.organization.id == refreshed.organization.id == org.id
