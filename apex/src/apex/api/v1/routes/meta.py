"""Public metadata: which optional features are enabled and whether sign-up is open."""

from fastapi import APIRouter

from apex.api.providers import AuthServiceDep
from apex.core.config import settings

router = APIRouter(prefix="/meta", tags=["meta"])


@router.get("/features")
async def get_features(service: AuthServiceDep) -> dict[str, list[str] | bool]:
    return {"features": sorted(settings.features), "signup_open": await service.signup_open()}
