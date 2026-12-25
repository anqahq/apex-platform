"""Authentication endpoints."""

import json
import logging
import secrets
from uuid import UUID, uuid4

from apex.api.middleware import get_request_id
from apex.core.error_safety import redact_secrets
from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.v1.schemas.auth import (
    OrganizationInfo,
    AcceptInviteRequest,
    InviteRequest,
    LoginRequest,
    LogoutRequest,
    RefreshTokenRequest,
    RegisterRequest,
    SsoConfigRequest,
    SsoConfigResponse,
    SwitchOrgRequest,
    TokenResponse,
    UserResponse,
)
from apex.api.dependencies import get_current_user_token, require_enterprise, require_permission
from apex.core.audit_actions import Action
from apex.services.audit_logger import AuditLogger, get_audit_logger
from apex.api.rate_limit import ip_rate_limit
from apex.core.config import settings
from apex.core.database import get_db
from apex.core.security import (
    create_access_token,
    create_refresh_token,
    decode_access_token,
    get_password_hash,
    verify_and_update_password,
)
from apex.repositories.role_repository import RoleRepository
from apex.services.role_service import RoleService
from apex.models.sso import SsoConfig
from apex.models.user import Organization, OrganizationMember, User
from apex.repositories.sso_repository import SsoConfigRepository
from apex.services.sso_registry import get_sso_handler, sign_relay_state, verify_relay_state

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

# Redis key helpers
_RT_PREFIX = "refresh_token"
_BRUTE_PREFIX = "login_attempts"


def _rt_key(token_hash: str) -> str:
    return f"{_RT_PREFIX}:{token_hash}"


def _brute_key(email: str) -> str:
    return f"{_BRUTE_PREFIX}:{email.lower()}"


async def _store_refresh_token(redis, user_id: str, org_id: str, role: str) -> str:
    """Mint a refresh token, persist its hash in Redis, return the plaintext."""
    if redis is None:
        logger.warning("Redis unavailable — refresh token issued but not stored; cannot be invalidated")
        token, _ = create_refresh_token()
        return token
    token, token_hash = create_refresh_token()
    payload = json.dumps({"user_id": user_id, "org_id": org_id, "role": role})
    ttl = settings.refresh_token_expire_days * 86400
    await redis.setex(_rt_key(token_hash), ttl, payload)
    return token


async def _revoke_refresh_token(redis, refresh_token: str) -> None:
    """Delete a refresh token hash from Redis."""
    if redis is None or not refresh_token:
        return
    import hashlib
    token_hash = hashlib.sha256(refresh_token.encode()).hexdigest()
    await redis.delete(_rt_key(token_hash))


async def _check_brute_force(redis, email: str) -> None:
    """Raise 429 if the email is currently locked out."""
    if redis is None:
        return
    count = await redis.get(_brute_key(email))
    if count and int(count) >= settings.login_max_attempts:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed login attempts. Try again in {settings.login_lockout_minutes} minutes.",
        )


async def _record_failed_attempt(redis, email: str) -> None:
    if redis is None:
        return
    key = _brute_key(email)
    count = await redis.incr(key)
    if count == 1:
        await redis.expire(key, settings.login_lockout_minutes * 60)


async def _clear_brute_force(redis, email: str) -> None:
    if redis is None:
        return
    await redis.delete(_brute_key(email))


async def get_current_user(
    token: str = Depends(get_current_user_token),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Get current authenticated user from JWT token."""
    token_data = decode_access_token(token)
    if not token_data:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
        )
    result = await db.execute(select(User).where(User.id == UUID(token_data.sub)))
    user = result.scalar_one_or_none()
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )
    return user


async def _build_token_response(
    user: User,
    organization: Organization,
    org_member: OrganizationMember,
    orgs: list,
    refresh_token: str,
    db: AsyncSession,
) -> TokenResponse:
    if user.is_super_admin:
        permissions = ["*"]
    else:
        role_service = RoleService(db)
        permissions = await role_service.resolve_permissions(user.id, organization.id)
    access_token = create_access_token(
        user_id=user.id,
        email=user.email,
        name=user.name,
        is_super_admin=user.is_super_admin,
        org_id=organization.id,
        org_role=org_member.role,
        permissions=permissions,
        orgs=orgs,
    )
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        user=UserResponse(
            id=str(user.id),
            email=user.email,
            name=user.name,
            is_super_admin=user.is_super_admin,
            current_org_id=str(organization.id),
            current_org_name=organization.name,
            current_role=org_member.role,
            permissions=permissions,
            organizations=orgs,
        ),
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(ip_rate_limit(limit=10, window=60, prefix="auth_register"))])
async def register(
    request: Request,
    body: RegisterRequest,
    db: AsyncSession = Depends(get_db),
):
    """Register a new user and create an organization."""
    result = await db.execute(select(User).where(User.email == body.email))
    if result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already registered")

    user = User(
        email=body.email,
        name=body.name,
        password_hash=get_password_hash(body.password),
        is_active=True,
        is_super_admin=False,
    )
    db.add(user)
    await db.flush()

    org_name = body.organization_name or f"{body.name or 'My'} Organization"
    org_slug = org_name.lower().replace(" ", "-") + f"-{uuid4().hex[:8]}"
    organization = Organization(name=org_name, slug=org_slug, subscription_tier="free")
    db.add(organization)
    await db.flush()

    org_member = OrganizationMember(
        user_id=user.id, organization_id=organization.id, role="org_admin", is_active=True
    )
    db.add(org_member)
    await db.flush()

    role_repo = RoleRepository(db)
    await role_repo.seed_builtins(organization.id)
    admin_role = await role_repo.get_by_name(organization.id, "admin")
    if admin_role:
        await role_repo.assign(user.id, admin_role.id, organization.id)

    await db.commit()

    orgs = [{"id": str(organization.id), "name": organization.name, "role": "org_admin"}]
    redis = getattr(request.app.state, "redis", None)
    refresh_token = await _store_refresh_token(redis, str(user.id), str(organization.id), "org_admin")
    return await _build_token_response(user, organization, org_member, orgs, refresh_token, db)


@router.post("/login", response_model=TokenResponse,
             dependencies=[Depends(ip_rate_limit(limit=10, window=60, prefix="auth_login"))])
async def login(
    request: Request,
    body: LoginRequest,
    db: AsyncSession = Depends(get_db),
):
    """Authenticate user and return JWT + refresh token."""
    redis = getattr(request.app.state, "redis", None)

    await _check_brute_force(redis, body.email)

    result = await db.execute(select(User).where(User.email == body.email))
    user = result.scalar_one_or_none()

    password_ok, upgraded_hash = (
        verify_and_update_password(body.password, user.password_hash)
        if user
        else (False, None)
    )
    if not user or not password_ok:
        await _record_failed_attempt(redis, body.email)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password")

    if upgraded_hash:
        user.password_hash = upgraded_hash
        await db.commit()

    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User account is inactive")

    await _clear_brute_force(redis, body.email)

    # force_sso: if the org requires SSO, reject password login with a pointer to the SSO URL.
    # We check the first active membership (same ordering used below).
    _sso_check = await db.execute(
        select(OrganizationMember, Organization)
        .join(Organization)
        .where(OrganizationMember.user_id == user.id, OrganizationMember.is_active.is_(True))
        .order_by(OrganizationMember.created_at)
        .limit(1)
    )
    _first = _sso_check.first()
    if _first:
        _sso_cfg = await db.execute(
            select(SsoConfig).where(
                SsoConfig.organization_id == _first[1].id,
                SsoConfig.force_sso.is_(True),
                SsoConfig.enabled.is_(True),
            )
        )
        if _sso_cfg.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"This organization requires SSO. Use /api/v1/auth/saml/{_first[1].slug}/login",
            )

    result = await db.execute(
        select(OrganizationMember, Organization)
        .join(Organization)
        .where(OrganizationMember.user_id == user.id, OrganizationMember.is_active.is_(True))
        .order_by(OrganizationMember.created_at)
    )
    memberships = result.all()
    if not memberships:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User has no active organization memberships")

    org_member, organization = memberships[0]
    orgs = [{"id": str(org.id), "name": org.name, "role": member.role} for member, org in memberships]

    refresh_token = await _store_refresh_token(redis, str(user.id), str(organization.id), org_member.role)
    return await _build_token_response(user, organization, org_member, orgs, refresh_token, db)


@router.post("/token/refresh", response_model=TokenResponse)
async def refresh_token_endpoint(
    request: Request,
    body: RefreshTokenRequest,
    db: AsyncSession = Depends(get_db),
):
    """Issue a new access + refresh token pair, invalidating the old refresh token."""
    import hashlib

    redis = getattr(request.app.state, "redis", None)
    if redis is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Token refresh requires Redis")

    token_hash = hashlib.sha256(body.refresh_token.encode()).hexdigest()
    raw = await redis.get(_rt_key(token_hash))
    if not raw:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token invalid or expired")

    payload = json.loads(raw)
    user_id = payload["user_id"]
    org_id = payload["org_id"]

    result = await db.execute(select(User).where(User.id == UUID(user_id)))
    user = result.scalar_one_or_none()
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")

    result = await db.execute(
        select(OrganizationMember, Organization)
        .join(Organization)
        .where(
            OrganizationMember.user_id == user.id,
            OrganizationMember.organization_id == UUID(org_id),
            OrganizationMember.is_active.is_(True),
        )
    )
    membership = result.first()
    if not membership:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization membership not found")

    org_member, organization = membership

    result = await db.execute(
        select(OrganizationMember, Organization)
        .join(Organization)
        .where(OrganizationMember.user_id == user.id, OrganizationMember.is_active.is_(True))
    )
    all_memberships = result.all()
    orgs = [{"id": str(org.id), "name": org.name, "role": member.role} for member, org in all_memberships]

    # Rotate: delete old token, issue new one
    await redis.delete(_rt_key(token_hash))
    new_refresh_token = await _store_refresh_token(redis, str(user.id), str(organization.id), org_member.role)
    return await _build_token_response(user, organization, org_member, orgs, new_refresh_token, db)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    body: LogoutRequest = Body(default_factory=LogoutRequest),
    current_user: User = Depends(get_current_user),
):
    """Invalidate the refresh token and clear conversation state."""
    redis = getattr(request.app.state, "redis", None)
    if body.refresh_token:
        await _revoke_refresh_token(redis, body.refresh_token)
    store = getattr(request.app.state, "conversation_state_store", None)
    if store is not None:
        await store.delete_all_for_user(current_user.id)
    return None


@router.get("/me", response_model=UserResponse)
async def get_current_user_info(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get current user information."""
    result = await db.execute(
        select(OrganizationMember, Organization)
        .join(Organization)
        .where(OrganizationMember.user_id == current_user.id, OrganizationMember.is_active.is_(True))
    )
    memberships = result.all()
    if not memberships:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User has no active organization memberships")

    orgs = [OrganizationInfo(id=str(org.id), name=org.name, role=member.role) for member, org in memberships]
    org_member, organization = memberships[0]
    if current_user.is_super_admin:
        permissions = ["*"]
    else:
        permissions = await RoleService(db).resolve_permissions(current_user.id, organization.id)

    return UserResponse(
        id=str(current_user.id),
        email=current_user.email,
        name=current_user.name,
        is_super_admin=current_user.is_super_admin,
        current_org_id=str(organization.id),
        current_org_name=organization.name,
        current_role=org_member.role,
        permissions=permissions,
        organizations=orgs,
    )


@router.post("/switch-org", response_model=TokenResponse)
async def switch_organization(
    request: Request,
    body: SwitchOrgRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Switch active organization and return new token pair."""
    result = await db.execute(
        select(OrganizationMember, Organization)
        .join(Organization)
        .where(
            OrganizationMember.user_id == current_user.id,
            OrganizationMember.organization_id == UUID(body.org_id),
            OrganizationMember.is_active.is_(True),
        )
    )
    membership = result.first()
    if not membership:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User is not a member of this organization")

    org_member, organization = membership

    result = await db.execute(
        select(OrganizationMember, Organization)
        .join(Organization)
        .where(OrganizationMember.user_id == current_user.id, OrganizationMember.is_active.is_(True))
    )
    all_memberships = result.all()
    orgs = [{"id": str(org.id), "name": org.name, "role": member.role} for member, org in all_memberships]

    redis = getattr(request.app.state, "redis", None)
    refresh_token = await _store_refresh_token(redis, str(current_user.id), str(organization.id), org_member.role)
    return await _build_token_response(current_user, organization, org_member, orgs, refresh_token, db)


@router.post("/invite", status_code=status.HTTP_201_CREATED)
async def invite_user(
    http_request: Request,
    request: InviteRequest,
    current_user: User = Depends(get_current_user),
    _p: dict = Depends(require_permission("org:members")),
    db: AsyncSession = Depends(get_db),
    audit: AuditLogger = Depends(get_audit_logger),
):
    """Admin invites a user to the current organization as end_user."""
    result = await db.execute(
        select(OrganizationMember)
        .where(OrganizationMember.user_id == current_user.id, OrganizationMember.is_active.is_(True))
        .order_by(OrganizationMember.created_at)
        .limit(1)
    )
    membership = result.scalar_one_or_none()
    if not membership:
        raise HTTPException(status_code=403, detail="No active organization membership")

    organization_id = membership.organization_id

    result = await db.execute(select(User).where(User.email == request.email))
    existing = result.scalar_one_or_none()
    if existing:
        result = await db.execute(
            select(OrganizationMember)
            .where(OrganizationMember.user_id == existing.id, OrganizationMember.organization_id == organization_id)
        )
        if result.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="User is already a member of this organization")
        org_member = OrganizationMember(user_id=existing.id, organization_id=organization_id, role="end_user", is_active=True)
        db.add(org_member)
        await db.commit()
        _principal = {"org_id": str(organization_id), "sub": str(current_user.id), "email": current_user.email}
        await audit.log(
            action=Action.MEMBER_INVITED,
            resource_type="member",
            resource_id=existing.id,
            payload={"email": request.email, "role": "end_user"},
            principal=_principal,
            request=http_request,
        )
        return {"message": "User added to organization", "email": request.email}

    invite_token = secrets.token_urlsafe(32)
    user = User(
        email=request.email,
        name=request.name,
        password_hash=get_password_hash(secrets.token_urlsafe(16)),
        is_active=False,
        is_super_admin=False,
        invite_token=invite_token,
    )
    db.add(user)
    await db.flush()

    org_member = OrganizationMember(user_id=user.id, organization_id=organization_id, role="end_user", is_active=True)
    db.add(org_member)
    await db.commit()

    _principal = {"org_id": str(organization_id), "sub": str(current_user.id), "email": current_user.email}
    await audit.log(
        action=Action.MEMBER_INVITED,
        resource_type="member",
        resource_id=user.id,
        payload={"email": request.email, "role": "end_user"},
        principal=_principal,
        request=http_request,
    )
    return {"invite_token": invite_token, "email": request.email}


# ---------------------------------------------------------------------------
# SAML SSO endpoints  (public — no JWT; login/acs/metadata work before a
# session exists.  Config CRUD is separately gated by require_enterprise.)
# ---------------------------------------------------------------------------

def _saml_request_meta(request: Request) -> dict:
    scheme = request.url.scheme
    host = request.url.hostname or "localhost"
    port = str(request.url.port or (443 if scheme == "https" else 80))
    return {
        "https": "on" if scheme == "https" else "off",
        "http_host": host,
        "server_port": port,
        "script_name": request.url.path,
        "get_data": dict(request.query_params),
        "post_data": {},
    }


def _saml_sp_urls(slug: str) -> tuple[str, str]:
    base = settings.public_base_url.rstrip("/")
    entity_id = f"{base}/api/v1/auth/saml/{slug}/metadata"
    acs_url = f"{base}/api/v1/auth/saml/{slug}/acs"
    return entity_id, acs_url


@router.get("/saml/{org_slug}/login")
async def saml_login(
    org_slug: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Initiate SAML SSO — redirects the browser to the IdP."""
    handler = get_sso_handler()
    if handler is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="SSO is not enabled on this instance")
    repo = SsoConfigRepository(db)
    cfg = await repo.get_by_org_slug(org_slug)
    if cfg is None or not cfg.enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="SSO not configured for this org")

    relay = sign_relay_state({"slug": org_slug, "next": "/dashboard"})
    redirect_url = await handler.get_login_url(cfg, relay, _saml_request_meta(request))
    return RedirectResponse(redirect_url, status_code=status.HTTP_302_FOUND)


@router.post("/saml/{org_slug}/acs")
async def saml_acs(
    org_slug: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """SAML Assertion Consumer Service — validates the IdP response, provisions the user,
    and redirects to the portal with JWT tokens in the URL fragment."""
    handler = get_sso_handler()
    if handler is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="SSO is not enabled on this instance")
    redis = getattr(request.app.state, "redis", None)
    repo = SsoConfigRepository(db)
    cfg = await repo.get_by_org_slug(org_slug)
    if cfg is None or not cfg.enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="SSO not configured for this org")

    form = await request.form()
    post_data = dict(form)
    relay_raw = post_data.get("RelayState", "")

    try:
        verify_relay_state(str(relay_raw))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid relay state: {exc}")

    try:
        assertion = await handler.parse_assertion(cfg, post_data, _saml_request_meta(request))
    except ValueError as exc:
        logger.warning("SAML assertion validation failed for org %s: %s", org_slug, redact_secrets(str(exc)))
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="SAML assertion validation failed")

    # Find-or-provision org member
    member = await _provision_sso_member(db, assertion, cfg, handler)

    result = await db.execute(
        select(OrganizationMember, Organization)
        .join(Organization)
        .where(
            OrganizationMember.user_id == member.user_id,
            OrganizationMember.is_active.is_(True),
        )
    )
    all_memberships = result.all()
    orgs = [{"id": str(org.id), "name": org.name, "role": m.role} for m, org in all_memberships]

    result2 = await db.execute(
        select(User).where(User.id == member.user_id)
    )
    user = result2.scalar_one()
    result3 = await db.execute(
        select(Organization).where(Organization.id == cfg.organization_id)
    )
    organization = result3.scalar_one()

    refresh_token = await _store_refresh_token(redis, str(user.id), str(organization.id), member.role)
    token_response = await _build_token_response(user, organization, member, orgs, refresh_token, db)

    # Redirect to portal with tokens in URL fragment (never logged by servers).
    portal = settings.portal_url.rstrip("/")
    fragment = (
        f"sso_access_token={token_response.access_token}"
        f"&sso_refresh_token={token_response.refresh_token}"
    )
    return RedirectResponse(
        f"{portal}/auth/sso-callback#{fragment}",
        status_code=status.HTTP_302_FOUND,
    )


@router.get("/saml/{org_slug}/metadata")
async def saml_metadata(
    org_slug: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Return SP metadata XML for pasting into the IdP."""
    handler = get_sso_handler()
    if handler is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="SSO is not enabled on this instance")
    repo = SsoConfigRepository(db)
    cfg = await repo.get_by_org_slug(org_slug)
    if cfg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="SSO not configured for this org")

    try:
        xml = await handler.get_sp_metadata(cfg, _saml_request_meta(request))
    except Exception as exc:
        rid = get_request_id(request)
        logger.error("SAML metadata failed: %s", redact_secrets(str(exc)), exc_info=True, extra={"request_id": rid})
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"SAML metadata unavailable. Request ID: {rid}",
        )

    return Response(content=xml, media_type="application/xml")


async def _provision_sso_member(
    db: AsyncSession,
    assertion,
    cfg: SsoConfig,
    handler,
) -> OrganizationMember:
    """Find or create an OrganizationMember for the authenticated SAML user."""
    result = await db.execute(
        select(User).where(User.email == assertion.email)
    )
    user = result.scalar_one_or_none()
    name = handler.extract_name(assertion, cfg)
    role = handler.extract_role(assertion, cfg)

    if user is None:
        # First SAML login — provision user without a password.
        user = User(
            email=assertion.email,
            name=name,
            password_hash=get_password_hash(secrets.token_urlsafe(32)),
            is_active=True,
            is_super_admin=False,
        )
        db.add(user)
        await db.flush()

    result2 = await db.execute(
        select(OrganizationMember).where(
            OrganizationMember.user_id == user.id,
            OrganizationMember.organization_id == cfg.organization_id,
        )
    )
    member = result2.scalar_one_or_none()

    if member is None:
        member = OrganizationMember(
            user_id=user.id,
            organization_id=cfg.organization_id,
            role=role,
            is_active=True,
        )
        db.add(member)
    else:
        # Sync name and role from IdP on every subsequent login.
        if name:
            user.name = name
        member.role = role

    await db.commit()
    await db.refresh(member)
    return member


# ---------------------------------------------------------------------------
# SSO config CRUD (org-admin + enterprise-gated)
# ---------------------------------------------------------------------------

@router.get("/sso", response_model=SsoConfigResponse)
async def get_sso_config(
    _: None = Depends(require_enterprise),
    __p: dict = Depends(require_permission("org:manage")),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return the SSO config for the caller's current org."""
    result = await db.execute(
        select(OrganizationMember)
        .where(OrganizationMember.user_id == current_user.id, OrganizationMember.is_active.is_(True))
        .order_by(OrganizationMember.created_at)
        .limit(1)
    )
    membership = result.scalar_one_or_none()
    if not membership:
        raise HTTPException(status_code=403, detail="No active org membership")

    repo = SsoConfigRepository(db)
    cfg = await repo.get_by_org(membership.organization_id)
    if cfg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No SSO config found")
    return _cfg_to_response(cfg)


@router.put("/sso", response_model=SsoConfigResponse)
async def upsert_sso_config(
    request: Request,
    body: SsoConfigRequest,
    _: None = Depends(require_enterprise),
    __p: dict = Depends(require_permission("org:manage")),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    audit: AuditLogger = Depends(get_audit_logger),
):
    """Create or update the SSO config for the caller's current org."""
    result = await db.execute(
        select(OrganizationMember, Organization)
        .join(Organization)
        .where(OrganizationMember.user_id == current_user.id, OrganizationMember.is_active.is_(True))
        .order_by(OrganizationMember.created_at)
        .limit(1)
    )
    membership = result.first()
    if not membership:
        raise HTTPException(status_code=403, detail="No active org membership")
    org_member, organization = membership

    if not body.metadata_url and not body.metadata_xml:
        raise HTTPException(status_code=400, detail="Provide either metadata_url or metadata_xml")

    entity_id, acs_url = _saml_sp_urls(organization.slug)
    attr_map = body.attribute_mapping or {
        "email": "email",
        "first_name": "first_name",
        "last_name": "last_name",
        "role": "role",
    }

    repo = SsoConfigRepository(db)
    cfg = await repo.upsert(
        org_id=organization.id,
        provider=body.provider,
        metadata_url=body.metadata_url,
        metadata_xml=body.metadata_xml,
        entity_id=entity_id,
        acs_url=acs_url,
        attribute_mapping=attr_map,
        enabled=body.enabled,
        force_sso=body.force_sso,
    )
    await db.commit()
    await db.refresh(cfg)
    _principal = {"org_id": str(organization.id), "sub": str(current_user.id), "email": current_user.email}
    sso_action = Action.SSO_ENABLED if body.enabled else Action.SSO_DISABLED
    await audit.log(
        action=sso_action,
        resource_type="sso_config",
        resource_id=cfg.id,
        payload={"provider": cfg.provider, "enabled": cfg.enabled, "force_sso": cfg.force_sso},
        principal=_principal,
        request=request,
    )
    return _cfg_to_response(cfg)


def _cfg_to_response(cfg: SsoConfig) -> SsoConfigResponse:
    return SsoConfigResponse(
        id=str(cfg.id),
        organization_id=str(cfg.organization_id),
        provider=cfg.provider,
        metadata_url=cfg.metadata_url,
        has_metadata_xml=bool(cfg.metadata_xml),
        entity_id=cfg.entity_id,
        acs_url=cfg.acs_url,
        attribute_mapping=cfg.attribute_mapping,
        enabled=cfg.enabled,
        force_sso=cfg.force_sso,
    )


@router.post("/accept-invite", response_model=TokenResponse)
async def accept_invite(
    request: Request,
    body: AcceptInviteRequest,
    db: AsyncSession = Depends(get_db),
):
    """Accept an invite and set password to activate the account."""
    result = await db.execute(select(User).where(User.invite_token == body.token))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=400, detail="Invalid or expired invite token")

    user.password_hash = get_password_hash(body.password)
    user.is_active = True
    user.invite_token = None
    await db.commit()

    result = await db.execute(
        select(OrganizationMember, Organization)
        .join(Organization)
        .where(OrganizationMember.user_id == user.id, OrganizationMember.is_active.is_(True))
        .limit(1)
    )
    membership = result.first()
    if not membership:
        raise HTTPException(status_code=500, detail="No organization membership found")

    org_member, organization = membership
    orgs = [{"id": str(organization.id), "name": organization.name, "role": org_member.role}]

    redis = getattr(request.app.state, "redis", None)
    refresh_token = await _store_refresh_token(redis, str(user.id), str(organization.id), org_member.role)
    return await _build_token_response(user, organization, org_member, orgs, refresh_token, db)
