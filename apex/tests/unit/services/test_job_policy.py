from datetime import datetime, timedelta, timezone

from apex.services import job_policy as jp

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def test_backoff_is_exponential_and_capped():
    assert [jp.backoff_delay_seconds(n) for n in (1, 2, 3, 4)] == [30, 60, 120, 240]
    assert jp.backoff_delay_seconds(0) == 30
    assert jp.backoff_delay_seconds(50) == jp.BACKOFF_CAP_SECONDS


def test_failure_retries_until_max_attempts():
    d = jp.decide_failure(1, 3, NOW)
    assert d.status == jp.QUEUED and d.run_after == NOW + timedelta(seconds=30)
    d = jp.decide_failure(2, 3, NOW)
    assert d.run_after == NOW + timedelta(seconds=60)


def test_failure_is_dead_at_max_attempts():
    d = jp.decide_failure(3, 3, NOW)
    assert d.status == jp.DEAD and d.run_after is None


def test_lease_expiry():
    past, future = NOW - timedelta(seconds=1), NOW + timedelta(seconds=1)
    assert jp.lease_expired(jp.RUNNING, past, NOW)
    assert not jp.lease_expired(jp.RUNNING, future, NOW)
    assert not jp.lease_expired(jp.QUEUED, past, NOW)
    assert not jp.lease_expired(jp.RUNNING, None, NOW)


def test_sanitize_error_redacts_and_truncates():
    from apex.services.job_policy import LAST_ERROR_MAX_CHARS, sanitize_error

    msg = (
        "connect postgresql://app:hunter2@db:5432/x failed; api_key=abc123 "
        "Authorization: Bearer abcdefghijklmnop key sk-abcdefghijklmnopqrstuv"
    )
    out = sanitize_error(msg)
    for leaked in ("hunter2", "abc123", "abcdefghijklmnop", "sk-abcdef"):
        assert leaked not in out
    assert "postgresql://***@db:5432/x" in out
    assert len(sanitize_error("x" * 10_000)) == LAST_ERROR_MAX_CHARS
