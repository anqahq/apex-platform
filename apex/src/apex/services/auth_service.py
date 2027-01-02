"""Authentication use cases: register, login, refresh, org switch, invites, SSO."""

import logging
import secrets
import time
from typing import NoReturn
from dataclasses import dataclass
from uuid import UUID, uuid4

from pydantic import EmailStr, TypeAdapter, ValidationError as PydanticValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from apex.core.config import settings
from apex.core.exceptions import (
    AuthenticationError,
    ForbiddenError,
    NotFoundError,
    ProcessingError,
    ValidationError,
)
from apex.core.signup import SIGNUP_CLOSED_MESSAGE
from apex.core.security import (
    create_access_token,
    get_password_hash,
    DUMMY_PASSWORD_HASH,
    verify_and_update_password,
)
from apex.models.sso import SsoConfig
from apex.models.user import Organization, OrganizationMember, User
from apex.repositories.role_repository import RoleRepository
from apex.repositories.sso_repository import SsoConfigRepository
from apex.repositories.user_repository import MembershipRepository, MembershipRow, UserRepository
from apex.services.auth_tokens import AssertionReplayGuard, LoginThrottle, RefreshTokenStore
from apex.services.model_bootstrap import ModelBootstrap
from apex.services.role_service import RoleService
from apex.services.sso_registry import normalize_public_base_url


@dataclass(frozen=True)
class AuthSession:
    user: User
    organization: Organization
    member: OrganizationMember
    orgs: list[dict]
    permissions: list[str]
    access_token: str
    refresh_token: str


@dataclass(frozen=True)
class InviteResult:
    user_id: UUID
    invite_token: str | None


def org_summaries(memberships: list[MembershipRow]) -> list[dict]:
    return [{"id": str(o.id), "name": o.name, "role": m.role} for m, o in memberships]


def sso_required_message(slug: str, *, sso_enabled: bool = True) -> str:
    if not sso_enabled:
        return (
            "Single sign-on is required for this organisation but is disabled on this server. "
            "Contact your administrator."
        )
    return f"This organization requires SSO. Use /api/v1/auth/saml/{slug}/login"


_EMAIL = TypeAdapter(EmailStr)
SSO_DENIED_MESSAGE = "SSO sign-in is not available for this account"


def normalize_email(email: str) -> str:
    """Same normalisation the register/login request schemas apply (EmailStr)."""
    try:
        return _EMAIL.validate_python(email)
    except PydanticValidationError:
        raise AuthenticationError("SAML assertion carries no valid email") from None


def saml_sp_urls(slug: str) -> tuple[str, str]:
    base = normalize_public_base_url(settings.public_base_url)
    return f"{base}/api/v1/auth/saml/{slug}/metadata", f"{base}/api/v1/auth/saml/{slug}/acs"

logger = logging.getLogger(__name__)


def _replay_ttl(not_on_or_after: float | None) -> int:
    """How long to remember an assertion id: until its NotOnOrAfter (plus clock-skew slack),
    bounded; a full day when the assertion carries none."""
    if not_on_or_after is None:
        return _REPLAY_DEFAULT_TTL
    return int(min(max(not_on_or_after - time.time() + _REPLAY_SKEW, _REPLAY_SKEW), _REPLAY_MAX_TTL))


_REPLAY_DEFAULT_TTL = 86400
_REPLAY_SKEW = 300
_REPLAY_MAX_TTL = 7 * 86400


class AuthService:
    def __init__(
        self,
        session: AsyncSession,
        users: UserRepository,
        memberships: MembershipRepository,
        sso_configs: SsoConfigRepository,
        role_repo: RoleRepository,
        role_service: RoleService,
        refresh_tokens: RefreshTokenStore,
        throttle: LoginThrottle,
        allow_signup: bool,
        model_bootstrap: ModelBootstrap | None = None,
        assertion_replay: AssertionReplayGuard | None = None,
    ):
        self.assertion_replay = assertion_replay or AssertionReplayGuard(None)
        self.model_bootstrap = model_bootstrap
        self.allow_signup = allow_signup
        self.session = session
        self.users = users
        self.memberships = memberships
        self.sso_configs = sso_configs
        self.role_repo = role_repo
        self.role_service = role_service
        self.refresh_tokens = refresh_tokens
        self.throttle = throttle

    async def _open_session(
        self,
        user: User,
        organization: Organization,
        member: OrganizationMember,
        orgs: list[dict],
        refresh_token: str,
        sso: bool = False,
    ) -> AuthSession:
        if user.is_super_admin:
            permissions = ["*"]
        else:
            permissions = await self.role_service.resolve_permissions(user.id, organization.id)
        access_token = create_access_token(
            user_id=user.id,
            email=user.email,
            name=user.name,
            is_super_admin=user.is_super_admin,
            org_id=organization.id,
            org_role=member.role,
            permissions=permissions,
            orgs=orgs,
            sso=sso,
        )
        return AuthSession(user, organization, member, orgs, permissions, access_token, refresh_token)

    async def _issue(
        self,
        user: User,
        organization: Organization,
        member: OrganizationMember,
        orgs: list[dict],
        sso: bool = False,
    ) -> AuthSession:
        refresh = await self.refresh_tokens.issue(
            str(user.id), str(organization.id), member.role, sso=sso
        )
        return await self._open_session(user, organization, member, orgs, refresh, sso=sso)

    async def signup_open(self) -> bool:
        return self.allow_signup or not await self.users.any_exists()

    async def _require_signup_open(self) -> None:
        if self.allow_signup:
            return
        await self.users.lock_signup()
        if await self.users.any_exists():
            raise ForbiddenError(SIGNUP_CLOSED_MESSAGE)

    async def register(
        self, email: str, name: str | None, password: str, organization_name: str | None
    ) -> AuthSession:
        await self._require_signup_open()
        matches = await self.users.find_by_email_ci(email)
        if len(matches) > 1 or (matches and not await self._is_unactivated(matches[0])):
            raise ValidationError("Email already registered")

        if matches:
            user = await self._claim_unactivated(
                matches[0], get_password_hash(password), name, email=email
            )
        else:
            user = await self.users.add(
                User(
                    email=email,
                    name=name,
                    password_hash=get_password_hash(password),
                    is_active=True,
                    is_super_admin=False,
                )
            )
        first_org = await self._is_first_org()
        org_name = organization_name or f"{name or 'My'} Organization"
        org_slug = org_name.lower().replace(" ", "-") + f"-{uuid4().hex[:8]}"
        organization = await self.memberships.add_organization(
            Organization(name=org_name, slug=org_slug, subscription_tier="free")
        )
        member = await self.memberships.add(
            OrganizationMember(
                user_id=user.id, organization_id=organization.id, role="org_admin", is_active=True
            )
        )
        await self.role_repo.seed_builtins(organization.id)
        admin_role = await self.role_repo.get_by_name(organization.id, "admin")
        if admin_role:
            await self.role_repo.assign(user.id, admin_role.id, organization.id)
        if first_org and self.model_bootstrap:
            await self.model_bootstrap.run(organization.id, user.id)
        await self.session.commit()

        orgs = [{"id": str(organization.id), "name": organization.name, "role": "org_admin"}]
        return await self._issue(user, organization, member, orgs)

    async def _is_unactivated(self, user: User) -> bool:
        """A never-activated account: created by an invitation, no real membership, nobody has
        signed in as it. Its owner is whoever proves the address first (register or SSO)."""
        return (
            not user.is_active
            and not user.is_super_admin
            and not await self.memberships.org_ids_any(user.id)
            and bool(await self.memberships.list_pending(user.id))
        )

    async def _claim_unactivated(
        self, user: User, password_hash: str, name: str | None, email: str | None = None
    ) -> User:
        """Activate with the claimer's credentials. Every pending invitation (and any role
        assignment for it) is deleted: proving an address here does not prove the invitee, so the
        claimer must not inherit access the inviting org meant for someone else. Inviting orgs
        invite the now-active account again once they have confirmed the owner, and that invitation goes through the accept flow."""
        user.password_hash = password_hash
        user.is_active = True
        if name:
            user.name = name
        if email:
            user.email = email
        for member, organization in await self.memberships.list_pending(user.id):
            await self.role_repo.delete_assignments(user.id, organization.id)
            await self.memberships.delete(member)
        return user

    async def _is_first_org(self) -> bool:
        if not self.model_bootstrap:
            return False
        await self.users.lock_signup()
        return not await self.memberships.any_organization_exists()

    async def login(self, email: str, password: str) -> AuthSession:
        await self.throttle.check(email)

        user = await self.users.get_by_email(email)
        password_ok, upgraded_hash = verify_and_update_password(
            password, user.password_hash if user else DUMMY_PASSWORD_HASH
        )
        if not user or not password_ok:
            await self.throttle.record_failure(email)
            raise AuthenticationError("Incorrect email or password")

        if upgraded_hash:
            user.password_hash = upgraded_hash
            await self.session.commit()

        if not user.is_active:
            raise ForbiddenError("User account is inactive")

        await self.throttle.clear(email)

        memberships = await self.memberships.list_active(user.id)
        if not memberships:
            raise ForbiddenError("User has no active organization memberships")
        allowed = await self._password_memberships(memberships)
        member, organization = allowed[0]
        return await self._issue(user, organization, member, org_summaries(allowed))

    async def _password_memberships(self, memberships: list[MembershipRow]) -> list[MembershipRow]:
        """The orgs a password session may use: never one that forces SSO. Refuses when none is left."""
        forced = await self.sso_configs.forced_org_ids({o.id for _, o in memberships})
        allowed = [row for row in memberships if row[1].id not in forced]
        if not allowed:
            raise ForbiddenError(self._sso_required(next(o for _, o in memberships if o.id in forced)))
        return allowed

    @staticmethod
    def _sso_required(organization: Organization) -> str:
        return sso_required_message(organization.slug, sso_enabled="sso" in settings.features)

    async def refresh(self, refresh_token: str) -> AuthSession:
        payload = await self.refresh_tokens.lookup(refresh_token)
        if not payload:
            raise AuthenticationError("Refresh token invalid or expired")

        user = await self.users.get(UUID(payload["user_id"]))
        if not user or not user.is_active:
            raise AuthenticationError("User not found or inactive")

        membership = await self.memberships.get_active(user.id, UUID(payload["org_id"]))
        if not membership:
            raise ForbiddenError("Organization membership not found")
        member, organization = membership
        sso = bool(payload.get("sso"))
        if sso:
            orgs = org_summaries([membership])
        else:
            orgs = org_summaries(await self._password_orgs_for(user, organization))

        await self.refresh_tokens.revoke(refresh_token)
        return await self._issue(user, organization, member, orgs, sso=sso)

    async def _password_orgs_for(self, user: User, organization: Organization) -> list[MembershipRow]:
        """Password-session org list; refuses when the session's own org forces SSO."""
        active = await self.memberships.list_active(user.id)
        forced = await self.sso_configs.forced_org_ids({o.id for _, o in active})
        if organization.id in forced:
            raise ForbiddenError(self._sso_required(organization))
        return [row for row in active if row[1].id not in forced]

    async def logout(self, refresh_token: str | None) -> None:
        if refresh_token:
            await self.refresh_tokens.revoke(refresh_token)

    async def _require_member(self, user: User, org_id: UUID) -> MembershipRow:
        membership = await self.memberships.get_active(user.id, org_id)
        if not membership:
            raise ForbiddenError("User is not a member of this organization")
        return membership

    async def profile(
        self, user: User, org_id: UUID, sso: bool = False
    ) -> tuple[MembershipRow, list[MembershipRow], list[str]]:
        """Current membership (the session's org), the orgs the session may list, permissions."""
        current = await self._require_member(user, org_id)
        if sso:
            orgs = [current]
        else:
            active = await self.memberships.list_active(user.id)
            forced = await self.sso_configs.forced_org_ids({o.id for _, o in active})
            if current[1].id in forced:
                raise ForbiddenError(self._sso_required(current[1]))
            orgs = [row for row in active if row[1].id not in forced]
        if user.is_super_admin:
            return current, orgs, ["*"]
        return current, orgs, await self.role_service.resolve_permissions(user.id, org_id)

    async def switch_org(
        self, user: User, org_id: str, confined_to: UUID | None = None
    ) -> AuthSession:
        """confined_to: the only org an SSO session may act in (None for password sessions)."""
        if confined_to is not None and UUID(org_id) != confined_to:
            raise ForbiddenError("This session is limited to its SSO organization")
        membership = await self._require_member(user, UUID(org_id))
        member, organization = membership
        sso = confined_to is not None
        active = [membership] if sso else await self._password_orgs_for(user, organization)
        return await self._issue(user, organization, member, org_summaries(active), sso=sso)

    async def invite(
        self, inviter: User, org_id: UUID, email: str, name: str | None
    ) -> tuple[InviteResult, UUID]:
        """Invite into org_id (the caller's session org, checked). Returns the result and org id.

        Either way the membership starts pending; it never counts as a membership before the
        invitee acts. An existing account sees it in its pending list and accepts or declines. A new
        address gets an inactive account and a link token for this one invitation."""
        await self._require_member(inviter, org_id)
        email = normalize_email(email)
        matches = await self.users.find_by_email_ci(email)
        if len(matches) > 1:
            raise ValidationError("Email matches more than one account")
        existing = matches[0] if matches else None
        if existing:
            if await self.memberships.get_any(existing.id, org_id):
                raise ValidationError("User is already a member of, or invited to, this organization")
            await self._require_not_sso_exclusive(existing.id)
            await self._require_forced_org_reachable(existing.id, org_id)
            await self.memberships.add(self._pending_member(existing.id, org_id, None))
            await self.session.commit()
            return InviteResult(existing.id, None), org_id

        invite_token = secrets.token_urlsafe(32)
        user = await self.users.add(
            User(
                email=email,
                name=name,
                password_hash=get_password_hash(secrets.token_urlsafe(16)),
                is_active=False,
                is_super_admin=False,
            )
        )
        await self.memberships.add(self._pending_member(user.id, org_id, invite_token))
        await self.session.commit()
        return InviteResult(user.id, invite_token), org_id

    @staticmethod
    def _pending_member(user_id: UUID, org_id: UUID, token: str | None) -> OrganizationMember:
        return OrganizationMember(
            user_id=user_id,
            organization_id=org_id,
            role="end_user",
            is_active=False,
            pending=True,
            invite_token=token,
        )

    async def _require_not_sso_exclusive(self, user_id: UUID) -> None:
        """SSO accounts keep exactly one org (see _provision_sso_member)."""
        orgs = await self.memberships.org_ids_any(user_id)
        if len(orgs) == 1 and await self.sso_configs.any_for_orgs(orgs):
            raise ValidationError("This account cannot be added to another organization")

    async def _require_forced_org_reachable(self, user_id: UUID, org_id: UUID) -> None:
        """A force_sso org is reachable only through SSO, and SSO accounts have exactly one org."""
        if await self.sso_configs.forced_org_ids({org_id}) and await self.memberships.list_active(user_id):
            raise ValidationError(
                "This organization requires single sign-on, which only works for accounts that "
                "belong to no other organization"
            )

    async def accept_invite(self, token: str, password: str) -> AuthSession:
        """Link flow for a new address: activates the account and only the invitation the token
        belongs to. A token never sets the password of an account that is already active."""
        row = await self.memberships.get_by_invite_token(token)
        user = await self.users.get(row[0].user_id) if row else None
        if row is None or user is None or user.is_active:
            raise ValidationError("Invalid or expired invite token")
        member, organization = row
        if await self.sso_configs.forced_org_ids({organization.id}):
            raise ForbiddenError(self._sso_required(organization))

        user.password_hash = get_password_hash(password)
        user.is_active = True
        self._activate(member)
        await self.session.commit()

        orgs = [{"id": str(organization.id), "name": organization.name, "role": member.role}]
        return await self._issue(user, organization, member, orgs)

    @staticmethod
    def _activate(member: OrganizationMember) -> None:
        member.is_active = True
        member.pending = False
        member.invite_token = None

    async def pending_invitations(self, user: User) -> list[MembershipRow]:
        return await self.memberships.list_pending(user.id)

    async def accept_invitation(self, user: User, org_id: UUID) -> MembershipRow:
        """Consent: only the addressee activates their own pending membership."""
        row = await self.memberships.get_pending(user.id, org_id)
        if row is None:
            raise NotFoundError("Invitation not found")
        await self._require_not_sso_exclusive(user.id)
        await self._require_forced_org_reachable(user.id, org_id)
        self._activate(row[0])
        await self.session.commit()
        return row

    async def decline_invitation(self, user: User, org_id: UUID) -> MembershipRow:
        row = await self.memberships.get_pending(user.id, org_id)
        if row is None:
            raise NotFoundError("Invitation not found")
        await self.memberships.delete(row[0])
        await self.session.commit()
        return row

    # --- SSO ---------------------------------------------------------------

    async def sso_config_for_slug(self, slug: str, require_enabled: bool) -> SsoConfig:
        cfg = await self.sso_configs.get_by_org_slug(slug)
        if cfg is None or (require_enabled and not cfg.enabled):
            raise NotFoundError("SSO not configured for this org")
        return cfg

    async def sso_login(self, cfg: SsoConfig, assertion, handler) -> AuthSession:
        """Sign in through the org's IdP. The session is confined to that org: an assertion proves
        identity to this org only, so it never opens the user's other organizations."""
        assertion_id = getattr(assertion, "assertion_id", None)
        if assertion_id and not await self.assertion_replay.claim(
            str(cfg.organization_id), assertion_id, _replay_ttl(getattr(assertion, "not_on_or_after", None))
        ):
            raise AuthenticationError("SAML assertion has already been used")
        member = await self._provision_sso_member(assertion, cfg, handler)
        user = await self.users.get(member.user_id)
        organization = await self.memberships.get_organization(cfg.organization_id)
        if user is None or organization is None:
            raise ProcessingError("SSO account could not be resolved")
        return await self._issue(
            user, organization, member, org_summaries([(member, organization)]), sso=True
        )

    def _refuse_sso(self, cfg: SsoConfig, reason: str) -> NoReturn:
        logger.warning("SSO refused for org %s: %s", cfg.organization_id, reason)
        raise ForbiddenError(SSO_DENIED_MESSAGE)

    async def _provision_sso_member(self, assertion, cfg: SsoConfig, handler) -> OrganizationMember:
        """Linking rule: an SSO account has exactly one org. An assertion creates a user for an
        unknown email, or signs in an existing user whose only membership is this org (a pending
        invite to this org is accepted). Anyone else (a member of another org, a super admin, a
        case-duplicate email) is refused, because the IdP owner must not be able to act as them."""
        email = normalize_email(assertion.email)
        matches = await self.users.find_by_email_ci(email)
        if len(matches) > 1:
            self._refuse_sso(cfg, "email matches more than one account")
        user = matches[0] if matches else None
        name = handler.extract_name(assertion, cfg)
        role = handler.extract_role(assertion, cfg)

        if user is None:
            user = await self.users.add(
                User(
                    email=email,
                    name=name,
                    password_hash=get_password_hash(secrets.token_urlsafe(32)),
                    is_active=True,
                    is_super_admin=False,
                )
            )
            member = await self.memberships.add(
                OrganizationMember(
                    user_id=user.id, organization_id=cfg.organization_id, role=role, is_active=True
                )
            )
        elif await self._is_unactivated(user):
            user = await self._claim_unactivated(user, get_password_hash(secrets.token_urlsafe(32)), name)
            member = await self.memberships.add(
                OrganizationMember(
                    user_id=user.id, organization_id=cfg.organization_id, role=role, is_active=True
                )
            )
        else:
            if user.is_super_admin:
                self._refuse_sso(cfg, "super admin account")
            if await self.memberships.org_ids_any(user.id) - {cfg.organization_id}:
                self._refuse_sso(cfg, "account is not exclusive to this org")
            existing = await self.memberships.get_any(user.id, cfg.organization_id)
            if existing is None:
                self._refuse_sso(cfg, "no membership")
            member = existing
            if not user.is_active or not member.is_active:
                self._refuse_sso(cfg, "deactivated")
            if name:
                user.name = name
            member.role = role

        await self.session.commit()
        await self.session.refresh(member)
        return member

    async def get_sso_config(self, user: User, org_id: UUID) -> SsoConfig:
        await self._require_member(user, org_id)
        cfg = await self.sso_configs.get_by_org(org_id)
        if cfg is None:
            raise NotFoundError("No SSO config found")
        return cfg

    async def upsert_sso_config(
        self, user: User, org_id: UUID, *, attribute_mapping: dict | None, **fields
    ) -> SsoConfig:
        _, organization = await self._require_member(user, org_id)
        if not fields["metadata_url"] and not fields["metadata_xml"]:
            raise ValidationError("Provide either metadata_url or metadata_xml")

        if fields.get("force_sso") and await self.memberships.org_ids_any(user.id) - {org_id}:
            raise ValidationError(
                "Force SSO cannot be enabled by an account that belongs to another organization: "
                "SSO accounts have exactly one organization, so you would lock yourself out. "
                "Use an account that belongs only to this organization."
            )

        entity_id, acs_url = saml_sp_urls(organization.slug)
        cfg = await self.sso_configs.upsert(
            org_id=organization.id,
            entity_id=entity_id,
            acs_url=acs_url,
            attribute_mapping=attribute_mapping
            or {"email": "email", "first_name": "first_name", "last_name": "last_name", "role": "role"},
            **fields,
        )
        await self.session.commit()
        await self.session.refresh(cfg)
        return cfg
