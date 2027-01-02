"""Pack endpoints: list the built-in packs, install one, or install an uploaded zip (thin)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Request, UploadFile, status
from pydantic import BaseModel

from apex.api.dependencies import require_permission
from apex.api.providers import KnowledgeServiceDep
from apex.api.rate_limit import principal_org_rate_limit
from apex.api.v1.agent_events import fire_agent_updated
from apex.api.v1.agent_providers import ManifestServiceDep, OrgId, UserId, WebhookServiceDep
from apex.core.audit_actions import Action
from apex.core.config import settings
from apex.core.exceptions import PayloadTooLargeError
from apex.services.audit_logger import AuditLogger, get_audit_logger
from apex.services.pack_service import InstallResult, PackService

router = APIRouter(prefix="/packs", tags=["packs"])

Audit = Annotated[AuditLogger, Depends(get_audit_logger)]

install_rate_limit = Depends(principal_org_rate_limit(limit=20, window=60, prefix="pack_install"))


def get_pack_service(knowledge: KnowledgeServiceDep, manifests: ManifestServiceDep) -> PackService:
    return PackService(knowledge, manifests)


PackServiceDep = Annotated[PackService, Depends(get_pack_service)]


class PackSummaryResponse(BaseModel):
    name: str
    agent_name: str
    description: str
    knowledge_bases: list[str]
    documents: int
    suites: int
    cases: int


class PackInstallResponse(BaseModel):
    pack: str
    agent_id: UUID
    agent_name: str
    knowledge_base_ids: dict[str, UUID]
    documents: int


async def _finish(
    result: InstallResult,
    request: Request,
    org_id: UUID,
    audit: AuditLogger,
    webhooks,
    principal: dict,
) -> PackInstallResponse:
    await fire_agent_updated(webhooks, org_id, result.agent_id, result.agent_name, ["pack:install"])
    await audit.log(
        action=Action.AGENT_CREATED,
        resource_type="agent",
        resource_id=result.agent_id,
        payload={"pack": result.pack, "documents": result.documents},
        principal=principal,
        request=request,
    )
    return PackInstallResponse(**result.__dict__)


@router.get(
    "", response_model=list[PackSummaryResponse], dependencies=[Depends(require_permission("agents:view"))]
)
async def list_packs(service: PackServiceDep):
    """The built-in packs shipped with this Apex."""
    return [s.__dict__ for s in await service.list_builtin()]


@router.post(
    "/install",
    response_model=PackInstallResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[install_rate_limit],
)
async def install_uploaded_pack(
    request: Request,
    org_id: OrgId,
    user_id: UserId,
    service: PackServiceDep,
    webhooks: WebhookServiceDep,
    audit: Audit,
    principal: Annotated[dict, Depends(require_permission("agents:create"))],
    _knowledge: Annotated[dict, Depends(require_permission("knowledge:create"))],
    file: UploadFile = File(...),
):
    """Install a pack from a .zip (`apex.yaml` + `knowledge/<kb>/<files>`)."""
    cap = settings.max_upload_size_mb * 1024 * 1024
    data = await file.read(cap + 1)
    if len(data) > cap:
        raise PayloadTooLargeError(f"The zip exceeds the {settings.max_upload_size_mb} MB upload limit.")
    pack = await service.load_upload(data)
    return await _finish(await service.install(org_id, user_id, pack), request, org_id, audit, webhooks, principal)


@router.post(
    "/{name}/install",
    response_model=PackInstallResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[install_rate_limit],
)
async def install_builtin_pack(
    name: str,
    request: Request,
    org_id: OrgId,
    user_id: UserId,
    service: PackServiceDep,
    webhooks: WebhookServiceDep,
    audit: Audit,
    principal: Annotated[dict, Depends(require_permission("agents:create"))],
    _knowledge: Annotated[dict, Depends(require_permission("knowledge:create"))],
):
    """Install a built-in pack by name."""
    pack = await service.load_builtin(name)
    return await _finish(await service.install(org_id, user_id, pack), request, org_id, audit, webhooks, principal)
