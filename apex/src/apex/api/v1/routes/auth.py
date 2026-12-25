"""Authentication endpoints (thin: validation, delegation, response mapping)."""

import logging
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Request, Response, status
from fastapi.responses import RedirectResponse

from apex.api.dependencies import require_enterprise, require_feature, require_permission
from apex.api.middleware import get_request_id
from apex.api.providers import AuthServiceDep, CurrentUser
from apex.api.rate_limit import ip_rate_limit
from apex.api.v1.mappers import sso_config_response, token_response, user_response
from apex.api.v1.schemas.auth import (
    AcceptInviteRequest,
    InviteRequest,
    LoginRequest,
    LogoutRequest,
    OrganizationInfo,
    RefreshTokenRequest,
    RegisterRequest,
    SsoConfigRequest,
    SsoConfigResponse,
    SwitchOrgRequest,
    TokenResponse,
    UserResponse,
)
from apex.core.audit_actions import Action
from apex.core.config import settings
from apex.core.error_safety import redact_secrets
from apex.core.exceptions import NotFoundError, ProcessingError, ValidationError, AuthenticationError
from apex.services.audit_logger import AuditLogger, get_audit_logger
from apex.services.sso_registry import get_sso_handler, sign_relay_state, verify_relay_state

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

Audit = Annotated[AuditLogger, Depends(get_audit_logger)]


def _principal(organization_id, user) -> dict:
    return {"org_id": str(organization_id), "sub": str(user.id), "email": user.email}


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(ip_rate_limit(limit=10, window=60, prefix="auth_register"))])
async def register(body: RegisterRequest, service: AuthServiceDep):
    """Register a new user and create an organization."""
    session = await service.register(body.email, body.name, body.password, body.organization_name)
    return token_response(session)


@router.post("/login", response_model=TokenResponse,
             dependencies=[Depends(ip_rate_limit(limit=10, window=60, prefix="auth_login"))])
async def login(body: LoginRequest, service: AuthServiceDep):
    """Authenticate user and return JWT + refresh token."""
    return token_response(await service.login(body.email, body.password))


@router.post("/token/refresh", response_model=TokenResponse)
async def refresh_token_endpoint(body: RefreshTokenRequest, service: AuthServiceDep):
    """Issue a new access + refresh token pair, invalidating the old refresh token."""
    return token_response(await service.refresh(body.refresh_token))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    current_user: CurrentUser,
    service: AuthServiceDep,
    body: LogoutRequest = Body(default_factory=LogoutRequest),
):
    """Invalidate the refresh token and clear conversation state."""
    await service.logout(body.refresh_token)
    store = getattr(request.app.state, "conversation_state_store", None)
    if store is not None:
        await store.delete_all_for_user(current_user.id)
    return None


@router.get("/me", response_model=UserResponse)
async def get_current_user_info(current_user: CurrentUser, service: AuthServiceDep):
    """Get current user information."""
    memberships, permissions = await service.profile(current_user)
    orgs = [OrganizationInfo(id=str(o.id), name=o.name, role=m.role) for m, o in memberships]
    member, organization = memberships[0]
    return user_response(current_user, organization, member, permissions, orgs)


@router.post("/switch-org", response_model=TokenResponse)
async def switch_organization(body: SwitchOrgRequest, current_user: CurrentUser, service: AuthServiceDep):
    """Switch active organization and return new token pair."""
    return token_response(await service.switch_org(current_user, body.org_id))


@router.post("/invite", status_code=status.HTTP_201_CREATED)
async def invite_user(
    http_request: Request,
    request: InviteRequest,
    current_user: CurrentUser,
    service: AuthServiceDep,
    audit: Audit,
    _p: dict = Depends(require_permission("org:members")),
):
    """Admin invites a user to the current organization as end_user."""
    result, organization_id = await service.invite(current_user, request.email, request.name)
    await audit.log(
        action=Action.MEMBER_INVITED,
        resource_type="member",
        resource_id=result.user_id,
        payload={"email": request.email, "role": "end_user"},
        principal=_principal(organization_id, current_user),
        request=http_request,
    )
    if result.invite_token is None:
        return {"message": "User added to organization", "email": request.email}
    return {"invite_token": result.invite_token, "email": request.email}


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


def _sso_handler():
    handler = get_sso_handler()
    if handler is None:
        raise NotFoundError("SSO is not enabled on this instance")
    return handler


@router.get("/saml/{org_slug}/login", dependencies=[Depends(require_feature("sso"))])
async def saml_login(org_slug: str, request: Request, service: AuthServiceDep):
    """Initiate SAML SSO — redirects the browser to the IdP."""
    handler = _sso_handler()
    cfg = await service.sso_config_for_slug(org_slug, require_enabled=True)
    relay = sign_relay_state({"slug": org_slug, "next": "/dashboard"})
    redirect_url = await handler.get_login_url(cfg, relay, _saml_request_meta(request))
    return RedirectResponse(redirect_url, status_code=status.HTTP_302_FOUND)


@router.post("/saml/{org_slug}/acs", dependencies=[Depends(require_feature("sso"))])
async def saml_acs(org_slug: str, request: Request, service: AuthServiceDep):
    """SAML Assertion Consumer Service — validates the IdP response, provisions the user,
    and redirects to the portal with JWT tokens in the URL fragment."""
    handler = _sso_handler()
    cfg = await service.sso_config_for_slug(org_slug, require_enabled=True)

    form = await request.form()
    post_data = dict(form)
    relay_raw = post_data.get("RelayState", "")

    try:
        verify_relay_state(str(relay_raw))
    except ValueError as exc:
        raise ValidationError(f"Invalid relay state: {exc}")

    try:
        assertion = await handler.parse_assertion(cfg, post_data, _saml_request_meta(request))
    except ValueError as exc:
        logger.warning("SAML assertion validation failed for org %s: %s", org_slug, redact_secrets(str(exc)))
        raise AuthenticationError("SAML assertion validation failed")

    session = await service.sso_login(cfg, assertion, handler)

    # Redirect to portal with tokens in URL fragment (never logged by servers).
    portal = settings.portal_url.rstrip("/")
    fragment = (
        f"sso_access_token={session.access_token}"
        f"&sso_refresh_token={session.refresh_token}"
    )
    return RedirectResponse(
        f"{portal}/auth/sso-callback#{fragment}",
        status_code=status.HTTP_302_FOUND,
    )


@router.get("/saml/{org_slug}/metadata", dependencies=[Depends(require_feature("sso"))])
async def saml_metadata(org_slug: str, request: Request, service: AuthServiceDep):
    """Return SP metadata XML for pasting into the IdP."""
    handler = _sso_handler()
    cfg = await service.sso_config_for_slug(org_slug, require_enabled=False)

    try:
        xml = await handler.get_sp_metadata(cfg, _saml_request_meta(request))
    except Exception as exc:
        rid = get_request_id(request)
        logger.error("SAML metadata failed: %s", redact_secrets(str(exc)), exc_info=True, extra={"request_id": rid})
        raise ProcessingError(f"SAML metadata unavailable. Request ID: {rid}")

    return Response(content=xml, media_type="application/xml")


# ---------------------------------------------------------------------------
# SSO config CRUD (org-admin + enterprise-gated)
# ---------------------------------------------------------------------------

@router.get(
    "/sso", response_model=SsoConfigResponse, dependencies=[Depends(require_feature("sso"))]
)
async def get_sso_config(
    current_user: CurrentUser,
    service: AuthServiceDep,
    _: None = Depends(require_enterprise),
    __p: dict = Depends(require_permission("org:manage")),
):
    """Return the SSO config for the caller's current org."""
    return sso_config_response(await service.get_sso_config(current_user))


@router.put(
    "/sso", response_model=SsoConfigResponse, dependencies=[Depends(require_feature("sso"))]
)
async def upsert_sso_config(
    request: Request,
    body: SsoConfigRequest,
    current_user: CurrentUser,
    service: AuthServiceDep,
    audit: Audit,
    _: None = Depends(require_enterprise),
    __p: dict = Depends(require_permission("org:manage")),
):
    """Create or update the SSO config for the caller's current org."""
    cfg = await service.upsert_sso_config(
        current_user,
        attribute_mapping=body.attribute_mapping,
        provider=body.provider,
        metadata_url=body.metadata_url,
        metadata_xml=body.metadata_xml,
        enabled=body.enabled,
        force_sso=body.force_sso,
    )
    await audit.log(
        action=Action.SSO_ENABLED if body.enabled else Action.SSO_DISABLED,
        resource_type="sso_config",
        resource_id=cfg.id,
        payload={"provider": cfg.provider, "enabled": cfg.enabled, "force_sso": cfg.force_sso},
        principal=_principal(cfg.organization_id, current_user),
        request=request,
    )
    return sso_config_response(cfg)


@router.post("/accept-invite", response_model=TokenResponse)
async def accept_invite(body: AcceptInviteRequest, service: AuthServiceDep):
    """Accept an invite and set password to activate the account."""
    return token_response(await service.accept_invite(body.token, body.password))
