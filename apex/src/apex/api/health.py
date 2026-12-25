"""Liveness and readiness endpoints."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

logger = logging.getLogger("uvicorn.error")

CHECK_TIMEOUT_SECONDS = 2.0
MIGRATIONS_DIR = Path(__file__).resolve().parents[3] / "migrations"

DB_PROBE_TTL_SECONDS = 2.0
NA_CHECKS = frozenset({"redis", "embedding"})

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


async def check_embedding(service: object | None) -> bool | None:
    """Informational: the model may load lazily, so a missing service is 'n/a', not a failure."""
    return None if service is None else True


async def verify_migrations(conn: AsyncConnection, heads: frozenset[str] | None) -> None:
    if not heads:
        raise RuntimeError("migration heads unknown")
    result = await conn.execute(text("SELECT version_num FROM alembic_version"))
    current = frozenset(row[0] for row in result)
    if current != heads:
        raise RuntimeError("database revision differs from migration heads")


async def check_migrations(engine: AsyncEngine, heads: frozenset[str] | None) -> None:
    async with engine.connect() as conn:
        await verify_migrations(conn, heads)


@dataclass(frozen=True)
class DbProbeResult:
    db_ok: bool
    migrations_ok: bool


class DbProbe:
    """One connection for the db and migrations checks; the result is reused for ``ttl`` seconds."""

    def __init__(
        self,
        engine: AsyncEngine,
        heads: frozenset[str] | None,
        ttl: float = DB_PROBE_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.engine, self.heads = engine, heads
        self._engine, self._heads, self._ttl, self._clock = engine, heads, ttl, clock
        self._lock = asyncio.Lock()
        self._cached: tuple[float, DbProbeResult] | None = None

    async def result(self) -> DbProbeResult:
        async with self._lock:
            now = self._clock()
            if self._cached is not None and now - self._cached[0] < self._ttl:
                return self._cached[1]
            result = await self._probe()
            self._cached = (self._clock(), result)
            return result

    async def _probe(self) -> DbProbeResult:
        try:
            async with self._engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
                try:
                    await verify_migrations(conn, self._heads)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Migration check failed: %s", type(exc).__name__)
                    return DbProbeResult(db_ok=True, migrations_ok=False)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Database check failed: %s", type(exc).__name__)
            return DbProbeResult(db_ok=False, migrations_ok=False)
        return DbProbeResult(db_ok=True, migrations_ok=True)

    async def check_db(self) -> None:
        if not (await self.result()).db_ok:
            raise RuntimeError("database unreachable")

    async def check_migrations(self) -> None:
        if not (await self.result()).migrations_ok:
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
    return "n/a" if result is None and check.name in NA_CHECKS else "ok"


async def run_checks(checks: list[Check], timeout: float = CHECK_TIMEOUT_SECONDS) -> dict[str, str]:
    results = await asyncio.gather(*(run_check(c, timeout) for c in checks))
    return {c.name: r for c, r in zip(checks, results)}


def build_checks(request: Request) -> list[Check]:
    from apex.core.database import engine

    state = request.app.state
    heads = getattr(state, "migration_heads", None)
    probe = getattr(state, "db_probe", None)
    if probe is None or (probe.engine, probe.heads) != (engine, heads):
        probe = state.db_probe = DbProbe(engine, heads)
    return [
        Check("db", probe.check_db),
        Check("redis", lambda: check_redis(getattr(state, "redis", None))),
        Check("embedding", lambda: check_embedding(getattr(state, "embedding_service", None))),
        Check("migrations", probe.check_migrations),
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
