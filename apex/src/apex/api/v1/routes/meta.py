"""Public metadata: which optional features are enabled."""

from fastapi import APIRouter

from apex.core.config import settings

router = APIRouter(prefix="/meta", tags=["meta"])


@router.get("/features")
async def get_features() -> dict[str, list[str]]:
    return {"features": sorted(settings.features)}
