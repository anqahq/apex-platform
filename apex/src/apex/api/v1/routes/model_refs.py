"""Model reference endpoints."""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import get_current_principal, require_permission
from apex.api.v1.schemas.connections import connection_response
from apex.api.v1.schemas.model_refs import ModelRefCreate, ModelRefResponse, ModelRefUpdate
from apex.core.database import get_db
from apex.core.security import has_permission
from apex.repositories.connection_repository import ConnectionRepository
from apex.repositories.model_ref_repository import ModelRefRepository
from apex.services.model_ref_service import ModelRefService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/model-refs", tags=["model-refs"])


def get_model_ref_service(db: AsyncSession = Depends(get_db)) -> ModelRefService:
    return ModelRefService(ModelRefRepository(db), ConnectionRepository(db))


def _to_response(mr, show_connection: bool = True) -> ModelRefResponse:
    """Readers without connections:view get the model ref without its embedded connection
    (base_url, key env var and last4, config), which /connections refuses them."""
    conn = getattr(mr, "connection", None) if show_connection else None
    return ModelRefResponse(
        id=mr.id,
        name=mr.name,
        runtime_id=mr.runtime_id,
        config=mr.config,
        connection_id=mr.connection_id,
        connection=connection_response(conn) if conn else None,
        organization_id=mr.organization_id,
        created_at=mr.created_at.isoformat(),
        updated_at=mr.updated_at.isoformat(),
    )


@router.post("", response_model=ModelRefResponse, status_code=status.HTTP_201_CREATED)
async def create_model_ref(
    payload: ModelRefCreate,
    user_data: dict = Depends(require_permission("connections:manage")),
    svc: ModelRefService = Depends(get_model_ref_service),
):
    organization_id = UUID(user_data.get("org_id"))
    mr = await svc.create_model_ref(
        organization_id=organization_id,
        name=payload.name,
        runtime_id=payload.runtime_id,
        connection_id=payload.connection_id,
        config=payload.config,
    )
    return _to_response(mr)


@router.get("", response_model=list[ModelRefResponse])
async def list_model_refs(
    skip: int = 0,
    limit: int = 100,
    user_data: dict = Depends(get_current_principal),
    svc: ModelRefService = Depends(get_model_ref_service),
):
    organization_id = UUID(user_data.get("org_id"))
    refs = await svc.list_model_refs(organization_id, skip=skip, limit=limit)
    show = has_permission(user_data.get("permissions", []), "connections:view")
    return [_to_response(mr, show) for mr in refs]


@router.get("/{model_ref_id}", response_model=ModelRefResponse)
async def get_model_ref(
    model_ref_id: UUID,
    user_data: dict = Depends(get_current_principal),
    svc: ModelRefService = Depends(get_model_ref_service),
):
    organization_id = UUID(user_data.get("org_id"))
    mr = await svc.get_model_ref(model_ref_id, organization_id)
    if not mr:
        raise HTTPException(status_code=404, detail="ModelRef not found")
    return _to_response(mr, has_permission(user_data.get("permissions", []), "connections:view"))


@router.put("/{model_ref_id}", response_model=ModelRefResponse)
async def update_model_ref(
    model_ref_id: UUID,
    payload: ModelRefUpdate,
    user_data: dict = Depends(require_permission("connections:manage")),
    svc: ModelRefService = Depends(get_model_ref_service),
):
    organization_id = UUID(user_data.get("org_id"))
    mr = await svc.update_model_ref(
        model_ref_id,
        organization_id,
        name=payload.name,
        runtime_id=payload.runtime_id,
        connection_id=payload.connection_id,
        config=payload.config,
    )
    if not mr:
        raise HTTPException(status_code=404, detail="ModelRef not found")
    return _to_response(mr)


@router.delete("/{model_ref_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_model_ref(
    model_ref_id: UUID,
    user_data: dict = Depends(require_permission("connections:manage")),
    svc: ModelRefService = Depends(get_model_ref_service),
):
    organization_id = UUID(user_data.get("org_id"))
    ok = await svc.delete_model_ref(model_ref_id, organization_id)
    if not ok:
        raise HTTPException(status_code=404, detail="ModelRef not found")
    return None

