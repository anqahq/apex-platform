"""Webhook CRUD and delivery endpoints."""

import json
import logging
import time
from datetime import datetime, timezone
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import get_current_principal
from apex.api.middleware import get_request_id
from apex.core.audit_actions import Action
from apex.core.error_safety import redact_secrets
from apex.services.audit_logger import AuditLogger, get_audit_logger
from apex.api.v1.schemas.webhooks import (
    WebhookCreate,
    WebhookCreateResponse,
    WebhookDeliveryResponse,
    WebhookResponse,
    WebhookTestResponse,
    WebhookUpdate,
)
from apex.core.database import get_db
from apex.core.security import (
    decrypt_secret,
    encrypt_secret,
    generate_webhook_secret,
    sign_webhook_payload,
)
from apex.repositories.webhook_repository import WebhookDeliveryRepository, WebhookRepository
from apex.jobs.enqueue import webhook_delivery_enqueuer
from apex.services.webhook_service import WebhookService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


def _get_webhook_service(request: Request, db: AsyncSession = Depends(get_db)) -> WebhookService:
    return WebhookService(
        webhook_repo=WebhookRepository(db),
        delivery_repo=WebhookDeliveryRepository(db),
        enqueue=webhook_delivery_enqueuer(db),
    )


def _webhook_to_response(webhook) -> WebhookResponse:
    return WebhookResponse(
        id=webhook.id,
        name=webhook.name,
        url=webhook.url,
        events=webhook.events or [],
        enabled=webhook.enabled,
        failure_count=webhook.failure_count,
        last_delivery_at=webhook.last_delivery_at.isoformat() if webhook.last_delivery_at else None,
        last_failure_at=webhook.last_failure_at.isoformat() if webhook.last_failure_at else None,
        created_at=webhook.created_at.isoformat(),
    )


def _delivery_to_response(delivery) -> WebhookDeliveryResponse:
    return WebhookDeliveryResponse(
        id=delivery.id,
        event=delivery.event,
        status=delivery.status,
        attempt_count=delivery.attempt_count,
        response_code=delivery.response_code,
        delivered_at=delivery.delivered_at.isoformat() if delivery.delivered_at else None,
        next_retry_at=delivery.next_retry_at.isoformat() if delivery.next_retry_at else None,
        created_at=delivery.created_at.isoformat(),
    )


@router.post("", response_model=WebhookCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_webhook(
    request: Request,
    data: WebhookCreate,
    user_data: dict = Depends(get_current_principal),
    svc: WebhookService = Depends(_get_webhook_service),
    audit: AuditLogger = Depends(get_audit_logger),
):
    org_id = UUID(user_data["org_id"])
    plaintext = generate_webhook_secret()
    encrypted = encrypt_secret(plaintext)

    webhook = await svc.webhook_repo.create(
        organization_id=org_id,
        name=data.name,
        url=str(data.url),
        secret_encrypted=encrypted,
        events=data.events,
        enabled=True,
        failure_count=0,
    )

    await audit.log(
        action=Action.WEBHOOK_CREATED,
        resource_type="webhook",
        resource_id=webhook.id,
        payload={"after": {"name": webhook.name, "events": webhook.events}},
        principal=user_data,
        request=request,
    )
    resp = WebhookCreateResponse(
        **_webhook_to_response(webhook).model_dump(),
        plaintext_secret=plaintext,
    )
    return resp


@router.get("", response_model=list[WebhookResponse])
async def list_webhooks(
    user_data: dict = Depends(get_current_principal),
    svc: WebhookService = Depends(_get_webhook_service),
):
    org_id = UUID(user_data["org_id"])
    webhooks = await svc.webhook_repo.list_by_org(org_id)
    return [_webhook_to_response(w) for w in webhooks]


@router.get("/{webhook_id}", response_model=WebhookResponse)
async def get_webhook(
    webhook_id: UUID,
    user_data: dict = Depends(get_current_principal),
    svc: WebhookService = Depends(_get_webhook_service),
):
    org_id = UUID(user_data["org_id"])
    webhook = await svc.webhook_repo.get(webhook_id)
    if not webhook or webhook.organization_id != org_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Webhook not found")
    return _webhook_to_response(webhook)


@router.patch("/{webhook_id}", response_model=WebhookResponse)
async def update_webhook(
    request: Request,
    webhook_id: UUID,
    data: WebhookUpdate,
    user_data: dict = Depends(get_current_principal),
    svc: WebhookService = Depends(_get_webhook_service),
    audit: AuditLogger = Depends(get_audit_logger),
):
    org_id = UUID(user_data["org_id"])
    webhook = await svc.webhook_repo.get(webhook_id)
    if not webhook or webhook.organization_id != org_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Webhook not found")

    updates = data.model_dump(exclude_none=True)
    if "url" in updates:
        updates["url"] = str(updates["url"])
    if updates:
        updated = await svc.webhook_repo.update(webhook_id, **updates)
        if updated is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Webhook not found")
        webhook = updated

    await audit.log(
        action=Action.WEBHOOK_UPDATED,
        resource_type="webhook",
        resource_id=webhook_id,
        payload={"after": {"name": webhook.name}},
        principal=user_data,
        request=request,
    )
    return _webhook_to_response(webhook)


@router.delete("/{webhook_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_webhook(
    request: Request,
    webhook_id: UUID,
    user_data: dict = Depends(get_current_principal),
    svc: WebhookService = Depends(_get_webhook_service),
    audit: AuditLogger = Depends(get_audit_logger),
):
    org_id = UUID(user_data["org_id"])
    webhook = await svc.webhook_repo.get(webhook_id)
    if not webhook or webhook.organization_id != org_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Webhook not found")
    await svc.webhook_repo.delete(webhook_id)
    await audit.log(
        action=Action.WEBHOOK_DELETED,
        resource_type="webhook",
        resource_id=webhook_id,
        principal=user_data,
        request=request,
    )


@router.get("/{webhook_id}/deliveries", response_model=list[WebhookDeliveryResponse])
async def list_deliveries(
    webhook_id: UUID,
    user_data: dict = Depends(get_current_principal),
    svc: WebhookService = Depends(_get_webhook_service),
):
    org_id = UUID(user_data["org_id"])
    webhook = await svc.webhook_repo.get(webhook_id)
    if not webhook or webhook.organization_id != org_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Webhook not found")

    deliveries = await svc.delivery_repo.list_by_webhook(webhook_id)
    return [_delivery_to_response(d) for d in deliveries]


@router.post("/{webhook_id}/test", response_model=WebhookTestResponse)
async def test_webhook(
    request: Request,
    webhook_id: UUID,
    user_data: dict = Depends(get_current_principal),
    svc: WebhookService = Depends(_get_webhook_service),
):
    org_id = UUID(user_data["org_id"])
    webhook = await svc.webhook_repo.get(webhook_id)
    if not webhook or webhook.organization_id != org_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Webhook not found")

    payload = {
        "id": str(uuid4()),
        "event": "ping",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "data": {"message": "Apex webhook test"},
    }
    payload_bytes = json.dumps(payload, default=str).encode()
    secret = decrypt_secret(webhook.secret_encrypted)
    signature = sign_webhook_payload(payload_bytes, secret)

    headers = {
        "Content-Type": "application/json",
        "X-Apex-Signature": signature,
        "X-Apex-Event": "ping",
        "X-Apex-Delivery": str(uuid4()),
        "User-Agent": "Apex-Webhooks/1.0",
    }

    start = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(str(webhook.url), content=payload_bytes, headers=headers)
        latency_ms = (time.monotonic() - start) * 1000
        return WebhookTestResponse(
            status_code=resp.status_code,
            response_body=resp.text[:4096],
            latency_ms=round(latency_ms, 2),
            delivered=resp.is_success,
        )
    except httpx.TimeoutException:
        latency_ms = (time.monotonic() - start) * 1000
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=f"Webhook URL did not respond within 10s (latency: {round(latency_ms, 2)}ms)",
        )
    except Exception as exc:
        rid = get_request_id(request)
        logger.warning(
            "Webhook test delivery failed: %s", redact_secrets(str(exc)), extra={"request_id": rid}
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Webhook delivery failed. Request ID: {rid}",
        )
