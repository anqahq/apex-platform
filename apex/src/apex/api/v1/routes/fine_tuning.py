"""Fine-tuning endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import get_current_principal, require_enterprise
from apex.core.database import get_db
from apex.repositories.evaluation_repository import EvaluationScoreRepository
from apex.services.fine_tuning_service import ExportRequest, FineTuningExportService, _MEDIA

router = APIRouter(
    prefix="/evaluation",
    tags=["fine-tuning"],
    dependencies=[Depends(require_enterprise)],
)


@router.post("/export")
async def export_fine_tuning(
    req: ExportRequest,
    principal: dict = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    svc = FineTuningExportService(EvaluationScoreRepository(db))
    media, ext = _MEDIA[req.format]
    return StreamingResponse(
        svc.stream(UUID(principal["org_id"]), req),
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="fine-tuning-export.{ext}"'},
    )
