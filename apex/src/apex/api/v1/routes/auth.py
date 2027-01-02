"""Authentication endpoints (thin: validation, delegation, response mapping)."""

import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Request, Response, status
from fastapi.responses import RedirectResponse

from apex.api.dependencies import get_current_user_from_token, require_feature, require_permission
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
    PendingInvitationResponse,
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
from apex.services.sso_registry import get_sso_handler, saml_request_meta, sign_relay_state, verify_relay_state

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

Audit = Annotated[AuditLogger, Depends(get_audit_logger)]


async def _current_org_id(claims: dict = Depends(get_current_user_from_token)) -> UUID:
    """The org of the token the request was made with (never the user's oldest membership)."""
    return UUID(claims["org_id"])


CurrentOrgId = Annotated[UUID, Depends(_current_org_id)]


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
async def get_current_user_info(
    current_user: CurrentUser,
    service: AuthServiceDep,
    claims: dict = Depends(get_current_user_from_token),
):
    """Current user, the session's org (from the token) and the orgs this session may use."""
    (member, organization), memberships, permissions = await service.profile(
        current_user, UUID(claims["org_id"]), bool(claims.get("sso"))
    )
    orgs = [OrganizationInfo(id=str(o.id), name=o.name, role=m.role) for m, o in memberships]
    return user_response(current_user, organization, member, permissions, orgs)


@router.post("/switch-org", response_model=TokenResponse)
async def switch_organization(
    body: SwitchOrgRequest,
    current_user: CurrentUser,
    service: AuthServiceDep,
    claims: dict = Depends(get_current_user_from_token),
):
    """Switch active organization and return new token pair (SSO sessions stay in their org)."""
    confined_to = UUID(claims["org_id"]) if claims.get("sso") else None
    return token_response(await service.switch_org(current_user, body.org_id, confined_to))


def _pending_response(row) -> PendingInvitationResponse:
    member, organization = row
    return PendingInvitationResponse(
        org_id=str(organization.id),
        org_name=organization.name,
        role=member.role,
        invited_at=member.created_at,
    )


@router.get("/invitations", response_model=list[PendingInvitationResponse])
async def list_my_invitations(current_user: CurrentUser, service: AuthServiceDep):
    """Invitations addressed to the signed-in user that are waiting for their answer."""
    return [_pending_response(row) for row in await service.pending_invitations(current_user)]


@router.post("/invitations/{org_id}/accept", response_model=PendingInvitationResponse)
async def accept_my_invitation(
    org_id: UUID, http_request: Request, current_user: CurrentUser, service: AuthServiceDep, audit: Audit
):
    """Accept an invitation: the membership becomes active (switch to it with /auth/switch-org)."""
    row = await service.accept_invitation(current_user, org_id)
    await audit.log(
        action=Action.MEMBER_INVITE_ACCEPTED,
        resource_type="member",
        resource_id=current_user.id,
        payload={"role": row[0].role},
        principal=_principal(org_id, current_user),
        request=http_request,
    )
    return _pending_response(row)


@router.post("/invitations/{org_id}/decline", status_code=status.HTTP_204_NO_CONTENT)
async def decline_my_invitation(
    org_id: UUID, http_request: Request, current_user: CurrentUser, service: AuthServiceDep, audit: Audit
):
    """Decline an invitation: the pending membership is removed."""
    await service.decline_invitation(current_user, org_id)
    await audit.log(
        action=Action.MEMBER_INVITE_DECLINED,
        resource_type="member",
        resource_id=current_user.id,
        payload={},
        principal=_principal(org_id, current_user),
        request=http_request,
    )
    return None


@router.post("/invite", status_code=status.HTTP_201_CREATED)
async def invite_user(
    http_request: Request,
    request: InviteRequest,
    current_user: CurrentUser,
    service: AuthServiceDep,
    audit: Audit,
    org_id: CurrentOrgId,
    _p: dict = Depends(require_permission("org:members")),
):
    """Admin invites a user to the session's organization as end_user."""
    result, organization_id = await service.invite(current_user, org_id, request.email, request.name)
    await audit.log(
        action=Action.MEMBER_INVITED,
        resource_type="member",
        resource_id=result.user_id,
        payload={"email": request.email, "role": "end_user"},
        principal=_principal(organization_id, current_user),
        request=http_request,
    )
    if result.invite_token is None:
        return {
            "message": "Invitation created. The user sees it once signed in and must accept it; nothing changes until then.",
            "email": request.email,
        }
    return {"invite_token": result.invite_token, "email": request.email}


# ---------------------------------------------------------------------------
# SAML SSO endpoints  (public — no JWT; login/acs/metadata work before a
# session exists.  Config CRUD needs org:manage.)
# ---------------------------------------------------------------------------

def _saml_request_meta(request: Request) -> dict:
    return saml_request_meta(settings.public_base_url, request.url.path, request.query_params)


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
        f"{portal}/sso-callback#{fragment}",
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
# SSO config CRUD (org-admin)
# ---------------------------------------------------------------------------

@router.get(
    "/sso", response_model=SsoConfigResponse, dependencies=[Depends(require_feature("sso"))]
)
async def get_sso_config(
    current_user: CurrentUser,
    service: AuthServiceDep,
    org_id: CurrentOrgId,
    __p: dict = Depends(require_permission("org:manage")),
):
    """Return the SSO config for the session's org."""
    return sso_config_response(await service.get_sso_config(current_user, org_id))


@router.put(
    "/sso", response_model=SsoConfigResponse, dependencies=[Depends(require_feature("sso"))]
)
async def upsert_sso_config(
    request: Request,
    body: SsoConfigRequest,
    current_user: CurrentUser,
    service: AuthServiceDep,
    audit: Audit,
    org_id: CurrentOrgId,
    __p: dict = Depends(require_permission("org:manage")),
):
    """Create or update the SSO config for the session's org."""
    cfg = await service.upsert_sso_config(
        current_user,
        org_id,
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
