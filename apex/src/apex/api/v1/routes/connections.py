"""Connection endpoints."""

import logging
from functools import lru_cache
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import require_permission
from apex.core.audit_actions import Action
from apex.services.audit_logger import AuditLogger, get_audit_logger
from apex.api.v1.schemas.connections import (
    ConnectionCreate,
    ConnectionResponse,
    ConnectionTestRequest,
    ConnectionTestResponse,
    ConnectionUpdate,
    ProviderModel,
    connection_response,
)
from apex.core.database import get_db
from apex.repositories.connection_repository import ConnectionRepository
from apex.repositories.model_ref_repository import ModelRefRepository
from apex.services.connection_probe import ModelListCache, TestResult
from apex.services.connection_service import ConnectionService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/connections", tags=["connections"])

MANAGE = "connections:manage"
VIEW = "connections:view"


@lru_cache(maxsize=1)
def get_model_cache() -> ModelListCache:
    return ModelListCache()


def get_connection_service(
    db: AsyncSession = Depends(get_db), cache: ModelListCache = Depends(get_model_cache)
) -> ConnectionService:
    return ConnectionService(
        ConnectionRepository(db), model_refs=ModelRefRepository(db), model_cache=cache
    )


def _actor_id(principal: dict) -> Optional[UUID]:
    try:
        return UUID(principal["sub"])
    except (KeyError, ValueError, TypeError):
        return None


def _secret(value) -> Optional[str]:
    return value.get_secret_value() if value is not None else None


async def _audit_test_failure(
    audit: AuditLogger, request: Request, principal: dict, result: TestResult, **payload
) -> None:
    if result.ok:
        return
    await audit.log(
        action=Action.CONNECTION_TEST_FAILED,
        resource_type="connection",
        resource_id=payload.pop("resource_id", None),
        payload={**payload, "error": result.error},
        principal=principal,
        request=request,
    )


@router.post("", response_model=ConnectionResponse, status_code=status.HTTP_201_CREATED)
async def create_connection(
    request: Request,
    payload: ConnectionCreate,
    user_data: dict = Depends(require_permission(MANAGE)),
    svc: ConnectionService = Depends(get_connection_service),
    audit: AuditLogger = Depends(get_audit_logger),
):
    organization_id = UUID(user_data.get("org_id"))
    conn, model_ref = await svc.create_connection_with_model(
        default_model=payload.default_model,
        organization_id=organization_id,
        name=payload.name,
        connection_type=payload.connection_type,
        provider=payload.provider,
        base_url=payload.base_url,
        auth_type=payload.auth_type,
        api_key_env_var=payload.api_key_env_var,
        api_key=_secret(payload.api_key),
        actor_id=_actor_id(user_data),
        config=payload.config,
    )
    await audit.log(
        action=Action.CONNECTION_CREATED,
        resource_type="connection",
        resource_id=conn.id,
        payload={
            "after": {
                "name": conn.name,
                "provider": conn.provider,
                "auth_type": conn.auth_type,
                "api_key_last4": conn.api_key_last4,
            }
        },
        principal=user_data,
        request=request,
    )
    response = connection_response(conn)
    response.default_model_ref_id = model_ref.id if model_ref else None
    return response


@router.post("/test", response_model=ConnectionTestResponse)
async def test_unsaved_connection(
    request: Request,
    payload: ConnectionTestRequest,
    user_data: dict = Depends(require_permission(MANAGE)),
    svc: ConnectionService = Depends(get_connection_service),
    audit: AuditLogger = Depends(get_audit_logger),
):
    result = await svc.test_unsaved(
        provider=payload.provider,
        connection_type=payload.connection_type,
        base_url=payload.base_url,
        api_key=_secret(payload.api_key),
        api_key_env_var=payload.api_key_env_var,
        api_version=payload.api_version,
    )
    await _audit_test_failure(
        audit, request, user_data, result,
        provider=payload.provider,
        api_key_last4=(_secret(payload.api_key) or "")[-4:] or None,
    )
    return ConnectionTestResponse(ok=result.ok, model_count=result.model_count, error=result.error)


@router.get("", response_model=list[ConnectionResponse])
async def list_connections(
    skip: int = 0,
    limit: int = 100,
    user_data: dict = Depends(require_permission(VIEW)),
    svc: ConnectionService = Depends(get_connection_service),
):
    organization_id = UUID(user_data.get("org_id"))
    conns = await svc.list_connections(organization_id, skip=skip, limit=limit)
    return [connection_response(c) for c in conns]


@router.get("/{connection_id}", response_model=ConnectionResponse)
async def get_connection(
    connection_id: UUID,
    user_data: dict = Depends(require_permission(VIEW)),
    svc: ConnectionService = Depends(get_connection_service),
):
    organization_id = UUID(user_data.get("org_id"))
    conn = await svc.get_connection(connection_id, organization_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found")
    return connection_response(conn)


@router.post("/{connection_id}/test", response_model=ConnectionTestResponse)
async def test_saved_connection(
    request: Request,
    connection_id: UUID,
    user_data: dict = Depends(require_permission(MANAGE)),
    svc: ConnectionService = Depends(get_connection_service),
    audit: AuditLogger = Depends(get_audit_logger),
):
    organization_id = UUID(user_data.get("org_id"))
    result = await svc.test_saved(connection_id, organization_id)
    await _audit_test_failure(audit, request, user_data, result, resource_id=connection_id)
    return ConnectionTestResponse(ok=result.ok, model_count=result.model_count, error=result.error)


@router.get("/{connection_id}/models", response_model=list[ProviderModel])
async def list_connection_models(
    connection_id: UUID,
    user_data: dict = Depends(require_permission(VIEW)),
    svc: ConnectionService = Depends(get_connection_service),
):
    organization_id = UUID(user_data.get("org_id"))
    models = await svc.list_models(connection_id, organization_id)
    return [ProviderModel(id=m.id, name=m.name) for m in models]


@router.put("/{connection_id}", response_model=ConnectionResponse)
async def update_connection(
    request: Request,
    connection_id: UUID,
    payload: ConnectionUpdate,
    user_data: dict = Depends(require_permission(MANAGE)),
    svc: ConnectionService = Depends(get_connection_service),
    audit: AuditLogger = Depends(get_audit_logger),
):
    organization_id = UUID(user_data.get("org_id"))
    conn = await svc.update_connection(
        connection_id,
        organization_id,
        api_key=_secret(payload.api_key),
        actor_id=_actor_id(user_data),
        name=payload.name,
        connection_type=payload.connection_type,
        provider=payload.provider,
        base_url=payload.base_url,
        auth_type=payload.auth_type,
        api_key_env_var=payload.api_key_env_var,
        config=payload.config,
    )
    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found")
    await audit.log(
        action=Action.CONNECTION_UPDATED,
        resource_type="connection",
        resource_id=connection_id,
        payload={"after": {"name": conn.name}},
        principal=user_data,
        request=request,
    )
    if payload.api_key is not None:
        await audit.log(
            action=Action.CONNECTION_KEY_REPLACED,
            resource_type="connection",
            resource_id=connection_id,
            payload={"after": {"api_key_last4": conn.api_key_last4}},
            principal=user_data,
            request=request,
        )
    return connection_response(conn)


@router.delete("/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connection(
    request: Request,
    connection_id: UUID,
    user_data: dict = Depends(require_permission(MANAGE)),
    svc: ConnectionService = Depends(get_connection_service),
    audit: AuditLogger = Depends(get_audit_logger),
):
    organization_id = UUID(user_data.get("org_id"))
    ok = await svc.delete_connection(connection_id, organization_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Connection not found")
    await audit.log(
        action=Action.CONNECTION_DELETED,
        resource_type="connection",
        resource_id=connection_id,
        principal=user_data,
        request=request,
    )
    return None
