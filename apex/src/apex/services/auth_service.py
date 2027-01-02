"""Authentication use cases: register, login, refresh, org switch, invites, SSO."""

import secrets
from dataclasses import dataclass
from uuid import UUID, uuid4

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
from apex.services.auth_tokens import LoginThrottle, RefreshTokenStore
from apex.services.model_bootstrap import ModelBootstrap
from apex.services.role_service import RoleService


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


def saml_sp_urls(slug: str) -> tuple[str, str]:
    base = settings.public_base_url.rstrip("/")
    return f"{base}/api/v1/auth/saml/{slug}/metadata", f"{base}/api/v1/auth/saml/{slug}/acs"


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
    ):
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
        )
        return AuthSession(user, organization, member, orgs, permissions, access_token, refresh_token)

    async def _issue(
        self, user: User, organization: Organization, member: OrganizationMember, orgs: list[dict]
    ) -> AuthSession:
        refresh = await self.refresh_tokens.issue(str(user.id), str(organization.id), member.role)
        return await self._open_session(user, organization, member, orgs, refresh)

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
        if await self.users.get_by_email(email):
            raise ValidationError("Email already registered")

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

        first = await self.memberships.first_active(user.id)
        if first and await self.sso_configs.get_forced(first[1].id):
            raise ForbiddenError(
                sso_required_message(first[1].slug, sso_enabled="sso" in settings.features)
            )

        memberships = await self.memberships.list_active(user.id)
        if not memberships:
            raise ForbiddenError("User has no active organization memberships")
        member, organization = memberships[0]
        return await self._issue(user, organization, member, org_summaries(memberships))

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
        orgs = org_summaries(await self.memberships.list_active(user.id))

        await self.refresh_tokens.revoke(refresh_token)
        return await self._issue(user, organization, member, orgs)

    async def logout(self, refresh_token: str | None) -> None:
        if refresh_token:
            await self.refresh_tokens.revoke(refresh_token)

    async def profile(self, user: User) -> tuple[list[MembershipRow], list[str]]:
        memberships = await self.memberships.list_active(user.id)
        if not memberships:
            raise NotFoundError("User has no active organization memberships")
        if user.is_super_admin:
            return memberships, ["*"]
        permissions = await self.role_service.resolve_permissions(user.id, memberships[0][1].id)
        return memberships, permissions

    async def switch_org(self, user: User, org_id: str) -> AuthSession:
        membership = await self.memberships.get_active(user.id, UUID(org_id))
        if not membership:
            raise ForbiddenError("User is not a member of this organization")
        member, organization = membership
        orgs = org_summaries(await self.memberships.list_active(user.id))
        return await self._issue(user, organization, member, orgs)

    async def invite(self, inviter: User, email: str, name: str | None) -> tuple[InviteResult, UUID]:
        """Returns the result and the inviting organization id."""
        first = await self.memberships.first_active(inviter.id)
        if not first:
            raise ForbiddenError("No active organization membership")
        organization_id = first[0].organization_id

        existing = await self.users.get_by_email(email)
        if existing:
            if await self.memberships.get_any(existing.id, organization_id):
                raise ValidationError("User is already a member of this organization")
            await self.memberships.add(
                OrganizationMember(
                    user_id=existing.id, organization_id=organization_id, role="end_user", is_active=True
                )
            )
            await self.session.commit()
            return InviteResult(existing.id, None), organization_id

        invite_token = secrets.token_urlsafe(32)
        user = await self.users.add(
            User(
                email=email,
                name=name,
                password_hash=get_password_hash(secrets.token_urlsafe(16)),
                is_active=False,
                is_super_admin=False,
                invite_token=invite_token,
            )
        )
        await self.memberships.add(
            OrganizationMember(
                user_id=user.id, organization_id=organization_id, role="end_user", is_active=True
            )
        )
        await self.session.commit()
        return InviteResult(user.id, invite_token), organization_id

    async def accept_invite(self, token: str, password: str) -> AuthSession:
        user = await self.users.get_by_invite_token(token)
        if not user:
            raise ValidationError("Invalid or expired invite token")

        user.password_hash = get_password_hash(password)
        user.is_active = True
        user.invite_token = None
        await self.session.commit()

        membership = await self.memberships.first_active(user.id)
        if not membership:
            raise ProcessingError("No organization membership found")
        member, organization = membership
        orgs = [{"id": str(organization.id), "name": organization.name, "role": member.role}]
        return await self._issue(user, organization, member, orgs)

    # --- SSO ---------------------------------------------------------------

    async def sso_config_for_slug(self, slug: str, require_enabled: bool) -> SsoConfig:
        cfg = await self.sso_configs.get_by_org_slug(slug)
        if cfg is None or (require_enabled and not cfg.enabled):
            raise NotFoundError("SSO not configured for this org")
        return cfg

    async def sso_login(self, cfg: SsoConfig, assertion, handler) -> AuthSession:
        member = await self._provision_sso_member(assertion, cfg, handler)
        memberships = await self.memberships.list_active(member.user_id)
        user = await self.users.get(member.user_id)
        organization = await self.memberships.get_organization(cfg.organization_id)
        if user is None or organization is None:
            raise ProcessingError("SSO account could not be resolved")
        return await self._issue(user, organization, member, org_summaries(memberships))

    async def _provision_sso_member(self, assertion, cfg: SsoConfig, handler) -> OrganizationMember:
        user = await self.users.get_by_email(assertion.email)
        name = handler.extract_name(assertion, cfg)
        role = handler.extract_role(assertion, cfg)

        if user is None:
            user = await self.users.add(
                User(
                    email=assertion.email,
                    name=name,
                    password_hash=get_password_hash(secrets.token_urlsafe(32)),
                    is_active=True,
                    is_super_admin=False,
                )
            )

        member = await self.memberships.get_any(user.id, cfg.organization_id)
        if member is None:
            member = OrganizationMember(
                user_id=user.id, organization_id=cfg.organization_id, role=role, is_active=True
            )
            self.session.add(member)
        else:
            if name:
                user.name = name
            member.role = role

        await self.session.commit()
        await self.session.refresh(member)
        return member

    async def get_sso_config(self, user: User) -> SsoConfig:
        first = await self.memberships.first_active(user.id)
        if not first:
            raise ForbiddenError("No active org membership")
        cfg = await self.sso_configs.get_by_org(first[0].organization_id)
        if cfg is None:
            raise NotFoundError("No SSO config found")
        return cfg

    async def upsert_sso_config(
        self, user: User, *, attribute_mapping: dict | None, **fields
    ) -> SsoConfig:
        first = await self.memberships.first_active(user.id)
        if not first:
            raise ForbiddenError("No active org membership")
        _, organization = first
        if not fields["metadata_url"] and not fields["metadata_xml"]:
            raise ValidationError("Provide either metadata_url or metadata_xml")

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
