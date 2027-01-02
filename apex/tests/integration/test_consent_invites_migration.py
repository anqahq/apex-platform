"""Data part of migration b3f7a1c9d205 on seeded rows (temp tables shadow the real ones, so the
shared test database is untouched)."""

import importlib.util
import os
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="DATABASE_URL not set — skipping integration tests",
)

MIGRATION = Path(__file__).resolve().parents[2] / "migrations/versions/b3f7a1c9d205_consent_based_invites.py"


def _migration():
    spec = importlib.util.spec_from_file_location("consent_migration", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TABLES = (
    "CREATE TEMP TABLE users (id uuid PRIMARY KEY, is_active boolean NOT NULL, invite_token text)",
    """CREATE TEMP TABLE organization_members (
        id uuid PRIMARY KEY, user_id uuid NOT NULL, organization_id uuid NOT NULL,
        created_at timestamptz NOT NULL, is_active boolean NOT NULL,
        pending boolean NOT NULL DEFAULT false, invite_token text)""",
)


async def _conn():
    from apex.core.database import engine

    conn = await engine.connect()
    trans = await conn.begin()
    for ddl in TABLES:
        await conn.execute(text(ddl))
    return conn, trans


async def _user(conn, *, active, token=None):
    uid = uuid4()
    await conn.execute(
        text("INSERT INTO users VALUES (:i, :a, :t)"), {"i": uid, "a": active, "t": token}
    )
    return uid


async def _member(conn, uid, day, *, active=True, pending=False, token=None):
    mid = uuid4()
    await conn.execute(
        text(
            "INSERT INTO organization_members VALUES "
            "(:i, :u, :o, make_timestamptz(2026, 1, :d, 0, 0, 0), :a, :p, :t)"
        ),
        {"i": mid, "u": uid, "o": uuid4(), "d": day, "a": active, "p": pending, "t": token},
    )
    return mid


async def _state(conn, mid):
    row = (await conn.execute(
        text("SELECT is_active, pending, invite_token FROM organization_members WHERE id = :i"),
        {"i": mid},
    )).first()
    return None if row is None else tuple(row)


@pytest.mark.asyncio
async def test_upgrade_makes_every_unconsented_row_pending_and_tokens_only_the_oldest():
    from apex.core.database import engine

    conn, trans = await _conn()
    try:
        invited = await _user(conn, active=False, token="link")
        oldest = await _member(conn, invited, 1)
        second = await _member(conn, invited, 2)  # B invited the same address on main
        deactivated = await _member(conn, invited, 3, active=False)
        active_user = await _user(conn, active=True)
        kept = await _member(conn, active_user, 1)

        for statement in _migration().UPGRADE_DATA_SQL:
            await conn.execute(text(statement))

        assert await _state(conn, oldest) == (False, True, "link")
        assert await _state(conn, second) == (False, True, None)
        assert await _state(conn, deactivated) == (False, False, None)
        assert await _state(conn, kept) == (True, False, None)
    finally:
        await trans.rollback()
        await conn.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_downgrade_restores_the_token_holder_and_drops_other_pending_rows():
    from apex.core.database import engine

    conn, trans = await _conn()
    try:
        invited = await _user(conn, active=False)
        holder = await _member(conn, invited, 1, active=False, pending=True, token="link")
        other = await _member(conn, invited, 2, active=False, pending=True)
        consent_user = await _user(conn, active=True)
        consent = await _member(conn, consent_user, 1, active=False, pending=True)
        real = await _member(conn, consent_user, 2)

        for statement in _migration().DOWNGRADE_DATA_SQL:
            await conn.execute(text(statement))

        assert await _state(conn, holder) == (True, False, "link")
        assert await _state(conn, other) is None
        assert await _state(conn, consent) is None
        assert await _state(conn, real) == (True, False, None)
        token = (await conn.execute(
            text("SELECT invite_token FROM users WHERE id = :i"), {"i": invited}
        )).scalar_one()
        assert token == "link"
    finally:
        await trans.rollback()
        await conn.close()
        await engine.dispose()
