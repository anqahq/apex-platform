"""Audit log viewer — enterprise-only, org-admin."""

import logging
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import get_current_principal, require_enterprise
from apex.core.audit_actions import Action
from apex.core.database import get_db
from apex.core.security import has_permission
from apex.repositories.audit_log_repository import AuditLogRepository

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/audit-logs",
    tags=["audit"],
    dependencies=[Depends(require_enterprise)],
)


def _require_admin(principal: dict = Depends(get_current_principal)) -> dict:
    if not has_permission(principal.get("permissions", []), "org:manage"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Audit logs require org-admin access.",
        )
    return principal


def _row_to_dict(row) -> dict:
    return {
        "id": str(row.id),
        "organization_id": str(row.organization_id),
        "user_id": str(row.user_id) if row.user_id else None,
        "user_email": row.user_email,
        "action": row.action,
        "resource_type": row.resource_type,
        "resource_id": row.resource_id,
        "ip_address": row.ip_address,
        "user_agent": row.user_agent,
        "payload": row.payload,
        "created_at": row.created_at.isoformat(),
    }


@router.get("")
async def list_audit_logs(
    principal: dict = Depends(_require_admin),
    user_id: UUID | None = None,
    action: str | None = None,
    resource_type: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
):
    org_id = UUID(principal["org_id"])
    repo = AuditLogRepository(db)
    rows, total = await repo.query(
        org_id,
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        start=start,
        end=end,
        limit=min(limit, 500),
        offset=offset,
    )
    return {
        "items": [_row_to_dict(r) for r in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/actions")
async def list_actions(principal: dict = Depends(_require_admin)):
    """Return the known action vocabulary for populating filter dropdowns."""
    return {"actions": [a.value for a in Action]}
