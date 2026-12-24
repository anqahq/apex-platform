"""AuditLogger — fire-and-forget, write-after-success, never blocks the caller."""

import logging
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from apex.core.database import get_db
from apex.repositories.audit_log_repository import AuditLogRepository

logger = logging.getLogger(__name__)


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host
    return None


def _uuid_or_none(value: str | None) -> UUID | None:
    if not value:
        return None
    try:
        return UUID(value)
    except (ValueError, AttributeError):
        return None


class AuditLogger:

    def __init__(self, repo: AuditLogRepository):
        self.repo = repo

    async def log(
        self,
        *,
        action: str,
        resource_type: str,
        resource_id=None,
        payload: dict | None = None,
        principal: dict,
        request: Request,
    ) -> None:
        auth = principal.get("_auth", "jwt")
        if auth == "api_key":
            key_id = principal.get("_api_key_id", "")
            user_id = None
            user_email = f"apikey:{key_id}"
        else:
            user_id = _uuid_or_none(principal.get("sub"))
            user_email = principal.get("email", "unknown")

        try:
            await self.repo.create(
                organization_id=UUID(principal["org_id"]),
                user_id=user_id,
                user_email=user_email,
                action=action,
                resource_type=resource_type,
                resource_id=str(resource_id) if resource_id is not None else None,
                ip_address=_client_ip(request),
                user_agent=request.headers.get("user-agent"),
                payload=payload,
            )
        except Exception:
            logger.exception("audit log write failed for action=%s", action)


def get_audit_logger(db: AsyncSession = Depends(get_db)) -> AuditLogger:
    return AuditLogger(AuditLogRepository(db))
