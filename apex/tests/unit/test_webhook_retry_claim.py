"""get_due_retries claims its rows so a second sweep (or worker) does not see them."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from apex.repositories.webhook_repository import WebhookDeliveryRepository


def _session(rows):
    session = MagicMock()
    result = MagicMock()
    result.scalars.return_value.all.return_value = rows
    session.execute = AsyncMock(return_value=result)
    session.flush = AsyncMock()
    return session


@pytest.mark.asyncio
async def test_due_retries_are_locked_skip_locked_and_pushed_forward():
    row = SimpleNamespace(next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=5))
    session = _session([row])
    before = datetime.now(timezone.utc)

    rows = await WebhookDeliveryRepository(session).get_due_retries(limit=10)

    assert rows == [row]
    stmt = session.execute.await_args.args[0]
    assert "FOR UPDATE SKIP LOCKED" in str(stmt.compile(dialect=postgresql.dialect()))
    assert row.next_retry_at > before + timedelta(minutes=1), "claimed row must leave the due window"
    session.flush.assert_awaited_once()
