"""Dependency injection for FastAPI."""

import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from apex.core.config import settings
from apex.core.database import get_db
from apex.core.security import (
    cap_scopes_by_creator,
    _scope_to_permission,
    _scopes_to_permissions,
    check_origin,
    decode_access_token,
    expand_permissions,
    has_permission,
    hmac_sha256,
)
from apex.repositories.agent_public_token_repository import AgentPublicTokenRepository
from apex.api.rate_limit import check_api_key_rate_limit, check_public_token_rate_limit

security = HTTPBearer()


@dataclass
class AgentSession:
    """Runtime principal for an external (non-member) caller.

    Carries no control-plane rights — it exists only to namespace a conversation
    and attribute traffic to the token that minted it.
    """

    agent_id: UUID
    organization_id: UUID
    principal: str    # "agent:{agent_id}:sess:{session_id}"
    session_id: str   # from X-Apex-Session header or freshly minted
    token_id: UUID    # which AgentPublicToken authenticated this request


def require_feature(name: str) -> Callable[[], None]:
    """Dependency factory: 404 (same shape as an unknown route) when the feature is off."""

    def dependency() -> None:
        if name not in settings.features:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")

    return dependency


async def get_current_user_token(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> str:
    """Extract JWT token from Authorization header."""
    return credentials.credentials


async def get_current_user_from_token(
    token: str = Depends(get_current_user_token),
) -> dict:
    """Decode and validate JWT token, return token data."""
    token_data = decode_access_token(token)
    if not token_data:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return token_data.dict()


async def get_agent_session(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> AgentSession:
    """Authenticate a public-plane request using a per-agent public token.

    Returns an AgentSession scoped to one agent. Never resolves an org member —
    anything reachable via this dependency is runtime-only.
    """
    raw_token = credentials.credentials

    if not raw_token.startswith("apx_pub_"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token format",
            headers={"WWW-Authenticate": "Bearer"},
        )

    fast_hash = hmac_sha256(raw_token, settings.secret_key)
    repo = AgentPublicTokenRepository(db)
    token_row = await repo.get_by_fast_hash(fast_hash)

    if token_row is None or not token_row.enabled or token_row.revoked_at is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token invalid or revoked",
            headers={"WWW-Authenticate": "Bearer"},
        )

    origin = request.headers.get("origin") or request.headers.get("referer")
    if not check_origin(origin, token_row.allowed_origins or []):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Origin not permitted for this token",
        )

    session_id = request.headers.get("X-Apex-Session") or secrets.token_urlsafe(16)
    principal = f"agent:{token_row.agent_id}:sess:{session_id}"

    # Per-token rate limit — enforced before returning the session so every
    # public route gets it for free without declaring an extra dependency.
    limit = token_row.rate_limit_per_min or settings.public_chat_rate_limit_per_min
    redis = getattr(request.app.state, "redis", None)
    await check_public_token_rate_limit(redis, token_row.agent_id, token_row.id, limit)

    # Fire-and-forget: record the access time. Uses the request-scoped session;
    # the commit in get_db will persist it when the request completes.
    await repo.touch_last_used(token_row.id)

    return AgentSession(
        agent_id=token_row.agent_id,
        organization_id=token_row.organization_id,
        principal=principal,
        session_id=session_id,
        token_id=token_row.id,
    )


async def _creator_permissions(db: AsyncSession, user_id: UUID, org_id: UUID) -> list[str] | None:
    """The key creator's current permissions in the org; None unless the creator is an active
    user with an active membership there (a super admin needs no membership)."""
    from apex.models.user import User
    from apex.repositories.user_repository import UserRepository
    from apex.services.role_service import RoleService

    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        return None
    if user.is_super_admin:
        return ["*"]
    if await UserRepository(db).get_active(user_id, org_id) is None:
        return None
    return await RoleService(db).resolve_permissions(user_id, org_id)


async def get_current_principal(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Resolve the caller from either a JWT or an org API key.

    Returns the same dict shape as get_current_user_from_token so downstream
    code reading org_id/permissions/sub is unchanged. API key callers also get
    _auth="api_key" and _scopes for use by require_scope.

    JWT callers get _auth="jwt". Routes that must reject API keys (e.g. token
    refresh, anything reading JWT-specific claims like orgs) should keep using
    get_current_user_from_token directly.
    """
    raw = credentials.credentials

    if raw.startswith("apex_"):
        from apex.repositories.api_key_repository import ApiKeyRepository

        fast_hash = hmac_sha256(raw, settings.secret_key)
        repo = ApiKeyRepository(db)
        key = await repo.get_by_fast_hash(fast_hash)

        if (
            key is None
            or key.revoked_at is not None
            or (
                key.expires_at is not None
                and key.expires_at < datetime.now(timezone.utc)
            )
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="API key invalid, expired, or revoked",
                headers={"WWW-Authenticate": "Bearer"},
            )

        redis = getattr(request.app.state, "redis", None)
        await check_api_key_rate_limit(redis, key.id, settings.api_key_rate_limit_per_min)
        await repo.touch_last_used(key.id)

        creator = (
            await _creator_permissions(db, key.user_id, key.organization_id)
            if key.user_id is not None
            else None
        )
        if creator is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="API key owner is no longer an active member; create a new key",
                headers={"WWW-Authenticate": "Bearer"},
            )
        scopes = cap_scopes_by_creator(list(key.scopes or []), creator)
        permissions = (
            expand_permissions(creator)
            if "*" in scopes
            else [p for p in _scopes_to_permissions(scopes) if has_permission(creator, p)]
        )

        return {
            "sub": str(key.user_id) if key.user_id else "",
            "org_id": str(key.organization_id),
            "permissions": permissions,
            "_auth": "api_key",
            "_scopes": scopes,
            "_api_key_id": str(key.id),
        }

    token_data = decode_access_token(raw)
    if not token_data:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    data = token_data.dict()
    data["_auth"] = "jwt"
    return data


def require_permission(permission: str):
    """Dependency factory — asserts the principal has the given permission string.

    Accepts any {resource}:{action} directly (e.g. "org:members", "agents:create").
    Works for both JWT callers (checks expanded permissions claim) and API-key
    callers (checks the permissions derived from their scopes). Wildcard rules
    ("*", "agents:*") are respected via has_permission.
    """
    async def dependency(
        principal: dict = Depends(get_current_principal),
    ) -> dict:
        if not has_permission(principal.get("permissions", []), permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions",
            )
        return principal

    return dependency


def require_jwt_permission(permission: str):
    """Like require_permission, but only a logged-in user's JWT counts (API keys get 401)."""

    async def dependency(
        principal: dict = Depends(get_current_user_from_token),
    ) -> dict:
        if not has_permission(principal.get("permissions", []), permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions",
            )
        return principal

    return dependency


def require_any_permission(*permissions: str):
    """Dependency factory — like require_permission, but any one of the permissions is enough."""
    async def dependency(
        principal: dict = Depends(get_current_principal),
    ) -> dict:
        held = principal.get("permissions", [])
        if not any(has_permission(held, p) for p in permissions):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions",
            )
        return principal

    return dependency


def require_scope(scope: str):
    """Dependency factory — asserts the principal has the required scope.

    For API key callers: checks _scopes list directly.
    For JWT callers: maps the scope to a permission and uses has_permission.
    """
    async def dependency(
        principal: dict = Depends(get_current_principal),
    ) -> dict:
        if principal.get("_auth") == "api_key":
            scopes = principal.get("_scopes", [])
            if "*" not in scopes and scope not in scopes:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"API key missing required scope: {scope}",
                )
        else:
            if not has_permission(principal.get("permissions", []), _scope_to_permission(scope)):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Insufficient permissions",
                )
        return principal

    return dependency
