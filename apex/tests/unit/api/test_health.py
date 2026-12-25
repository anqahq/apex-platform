import asyncio

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from apex.api import health
from apex.api.health import Check, build_checks, router


async def _ok():
    return True


async def _na():
    return None


async def _boom():
    raise RuntimeError("secret-host.internal:5432 password=hunter2")


async def _hang():
    await asyncio.sleep(10)


def _client(checks):
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[build_checks] = lambda: checks
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


def _all(**over):
    base = {"db": _ok, "redis": _na, "embedding": _ok, "migrations": _ok, "startup": _ok}
    base.update(over)
    return [Check(n, f) for n, f in base.items()]


@pytest.mark.asyncio
async def test_ready_all_ok():
    async with _client(_all()) as c:
        r = await c.get("/health/ready")
    assert r.status_code == 200
    assert r.json() == {
        "status": "ok",
        "checks": {"db": "ok", "redis": "n/a", "embedding": "ok", "migrations": "ok", "startup": "ok"},
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["db", "redis", "embedding", "migrations", "startup"])
@pytest.mark.parametrize("fail", [_boom, _hang])
async def test_ready_failing_check(name, fail, monkeypatch):
    monkeypatch.setattr(health, "CHECK_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(health.run_checks, "__defaults__", (0.05,))
    async with _client(_all(**{name: fail})) as c:
        r = await c.get("/health/ready")
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "unavailable"
    assert body["checks"][name] == "error"
    assert "hunter2" not in r.text and "secret-host" not in r.text


@pytest.mark.asyncio
async def test_live_ok_when_everything_fails():
    names = ["db", "redis", "embedding", "migrations", "startup"]
    async with _client(_all(**{n: _boom for n in names})) as c:
        r = await c.get("/health/live")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


class _Engine:
    def __init__(self, rows):
        self.rows = rows

    def connect(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def execute(self, *_):
        return [(r,) for r in self.rows]


@pytest.mark.asyncio
async def test_migrations_check_stale_and_current():
    heads = frozenset({"b"})
    await health.check_migrations(_Engine(["b"]), heads)
    with pytest.raises(RuntimeError):
        await health.check_migrations(_Engine(["a"]), heads)
    with pytest.raises(RuntimeError):
        await health.check_migrations(_Engine([]), None)


def test_real_migration_heads_readable():
    assert health.read_migration_heads()


@pytest.mark.asyncio
async def test_existing_health_unchanged(monkeypatch):
    from apex.api import main

    class _Conn:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def execute(self, *_):
            return None

    class _E:
        def connect(self):
            return _Conn()

    monkeypatch.setattr(main, "engine", _E())
    main.app.state.redis = None
    async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://t") as c:
        r = await c.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "db": "ok", "redis": "n/a"}


@pytest.mark.asyncio
async def test_missing_embedding_service_does_not_fail_readiness():
    async with _client(_all(embedding=lambda: health.check_embedding(None))) as c:
        r = await c.get("/health/ready")
    assert r.status_code == 200
    assert r.json()["checks"]["embedding"] == "n/a"


class _CountingEngine(_Engine):
    def __init__(self, rows):
        super().__init__(rows)
        self.connects = 0

    def connect(self):
        self.connects += 1
        return self


@pytest.mark.asyncio
async def test_db_probe_uses_one_connection_and_caches():
    now = [0.0]
    engine = _CountingEngine(["b"])
    probe = health.DbProbe(engine, frozenset({"b"}), ttl=2.0, clock=lambda: now[0])
    await asyncio.gather(probe.check_db(), probe.check_migrations())
    assert engine.connects == 1
    now[0] = 1.9
    await probe.check_db()
    assert engine.connects == 1
    now[0] = 2.1
    await probe.check_db()
    assert engine.connects == 2


@pytest.mark.asyncio
async def test_db_probe_reports_stale_migrations_but_db_ok():
    probe = health.DbProbe(_CountingEngine(["a"]), frozenset({"b"}))
    await probe.check_db()
    with pytest.raises(RuntimeError):
        await probe.check_migrations()
