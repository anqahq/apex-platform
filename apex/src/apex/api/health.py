"""Liveness and readiness endpoints."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger("uvicorn.error")

CHECK_TIMEOUT_SECONDS = 2.0
MIGRATIONS_DIR = Path(__file__).resolve().parents[3] / "migrations"

CheckFn = Callable[[], Awaitable[bool | None]]


@dataclass(frozen=True)
class Check:
    name: str
    run: CheckFn


def read_migration_heads(script_location: Path = MIGRATIONS_DIR) -> frozenset[str]:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config()
    cfg.set_main_option("script_location", str(script_location))
    return frozenset(ScriptDirectory.from_config(cfg).get_heads())


async def check_db(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))


async def check_redis(redis: object | None) -> bool | None:
    """Returns None for 'n/a' (no client configured)."""
    if redis is None:
        return None
    await redis.ping()  # type: ignore[attr-defined]
    return True


async def check_embedding(service: object | None) -> None:
    if service is None:
        raise RuntimeError("embedding service not loaded")


async def check_migrations(engine: AsyncEngine, heads: frozenset[str] | None) -> None:
    if not heads:
        raise RuntimeError("migration heads unknown")
    async with engine.connect() as conn:
        result = await conn.execute(text("SELECT version_num FROM alembic_version"))
        current = frozenset(row[0] for row in result)
    if current != heads:
        raise RuntimeError("database revision differs from migration heads")


async def check_started(ready: bool) -> None:
    if not ready:
        raise RuntimeError("startup not finished")


async def run_check(check: Check, timeout: float = CHECK_TIMEOUT_SECONDS) -> str:
    try:
        result = await asyncio.wait_for(check.run(), timeout)
    except Exception as exc:  # noqa: BLE001 - details are logged, never returned
        logger.warning("Readiness check %s failed: %s", check.name, type(exc).__name__)
        return "error"
    return "n/a" if result is None and check.name == "redis" else "ok"


async def run_checks(checks: list[Check], timeout: float = CHECK_TIMEOUT_SECONDS) -> dict[str, str]:
    results = await asyncio.gather(*(run_check(c, timeout) for c in checks))
    return {c.name: r for c, r in zip(checks, results)}


def build_checks(request: Request) -> list[Check]:
    from apex.core.database import engine

    state = request.app.state
    return [
        Check("db", lambda: check_db(engine)),
        Check("redis", lambda: check_redis(getattr(state, "redis", None))),
        Check("embedding", lambda: check_embedding(getattr(state, "embedding_service", None))),
        Check("migrations", lambda: check_migrations(engine, getattr(state, "migration_heads", None))),
        Check("startup", lambda: check_started(bool(getattr(state, "app_ready", False)))),
    ]


router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
async def ready(checks: list[Check] = Depends(build_checks)) -> JSONResponse:
    results = await run_checks(checks)
    ok = all(v in ("ok", "n/a") for v in results.values())
    return JSONResponse(
        status_code=status.HTTP_200_OK if ok else status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"status": "ok" if ok else "unavailable", "checks": results},
    )
