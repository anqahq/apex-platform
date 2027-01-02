"""Org API key management endpoints (create / list / revoke)."""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import require_jwt_permission
from apex.core.audit_actions import Action
from apex.services.audit_logger import AuditLogger, get_audit_logger
from apex.api.v1.schemas.api_keys import ApiKeyCreateResponse, ApiKeyCreate, ApiKeyResponse
from apex.core.database import get_db
from apex.repositories.api_key_repository import ApiKeyRepository

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api-keys", tags=["api-keys"])


def _key_to_response(key) -> ApiKeyResponse:
    return ApiKeyResponse(
        id=key.id,
        name=key.name,
        key_prefix=key.key_prefix,
        scopes=key.scopes or [],
        last_used_at=key.last_used_at.isoformat() if key.last_used_at else None,
        expires_at=key.expires_at.isoformat() if key.expires_at else None,
        revoked_at=key.revoked_at.isoformat() if key.revoked_at else None,
        created_at=key.created_at.isoformat(),
    )


@router.post("", response_model=ApiKeyCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_api_key(
    request: Request,
    body: ApiKeyCreate,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(require_jwt_permission("org:manage")),
    audit: AuditLogger = Depends(get_audit_logger),
):
    """Create a new org API key. The plaintext key is returned exactly once."""
    org_id = UUID(user_data["org_id"])
    user_id_str = user_data.get("sub")
    user_id = UUID(user_id_str) if user_id_str else None

    repo = ApiKeyRepository(db)
    key, plaintext = await repo.create_key(
        org_id=org_id,
        user_id=user_id,
        name=body.name,
        scopes=body.scopes,
        expires_at=body.expires_at,
    )
    await audit.log(
        action=Action.API_KEY_CREATED,
        resource_type="api_key",
        resource_id=key.id,
        payload={"after": {"name": key.name, "scopes": key.scopes}},
        principal=user_data,
        request=request,
    )
    return ApiKeyCreateResponse(**_key_to_response(key).model_dump(), plaintext_key=plaintext)


@router.get("", response_model=list[ApiKeyResponse])
async def list_api_keys(
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(require_jwt_permission("org:manage")),
):
    """List all API keys for the current org (no plaintext, no hashes)."""
    org_id = UUID(user_data["org_id"])
    repo = ApiKeyRepository(db)
    keys = await repo.list_by_org(org_id)
    return [_key_to_response(k) for k in keys]


@router.delete("/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_api_key(
    request: Request,
    key_id: UUID,
    db: AsyncSession = Depends(get_db),
    user_data: dict = Depends(require_jwt_permission("org:manage")),
    audit: AuditLogger = Depends(get_audit_logger),
):
    """Revoke an API key immediately. In-flight requests using it receive 401."""
    org_id = UUID(user_data["org_id"])
    repo = ApiKeyRepository(db)
    key = await repo.get(key_id)
    if not key or key.organization_id != org_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API key not found")
    await repo.revoke(key_id)
    await audit.log(
        action=Action.API_KEY_REVOKED,
        resource_type="api_key",
        resource_id=key_id,
        payload={"name": key.name},
        principal=user_data,
        request=request,
    )
