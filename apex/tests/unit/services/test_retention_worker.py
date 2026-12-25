"""Unit tests for retention_worker.run_once (mocked repos)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from apex.retention_worker import run_once


# ── helpers ──────────────────────────────────────────────────────────────────

def _make_policy(
    *,
    org_id=None,
    enabled=True,
    conv_days=None,
    audit_days=None,
    eval_days=None,
):
    p = MagicMock()
    p.organization_id = org_id or uuid4()
    p.enabled = enabled
    p.retain_conversations_days = conv_days
    p.retain_audit_logs_days = audit_days
    p.retain_eval_scores_days = eval_days
    return p


def _make_session(policies: list):
    """Return a fake AsyncSession whose RetentionPolicyRepository.list_enabled yields policies."""
    session = MagicMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    return session


def _patch_repos(policies, *, conv_deleted=5, audit_deleted=3, eval_deleted=2, saved_deleted=1):
    retention_repo = AsyncMock()
    retention_repo.list_enabled.return_value = policies

    chat_repo = AsyncMock()
    chat_repo.delete_older_than.return_value = conv_deleted

    audit_repo = AsyncMock()
    audit_repo.delete_older_than.return_value = audit_deleted
    audit_repo.create = AsyncMock()

    eval_score_repo = AsyncMock()
    eval_score_repo.delete_older_than.return_value = eval_deleted

    saved_conv_repo = AsyncMock()
    saved_conv_repo.delete_older_than.return_value = saved_deleted

    return retention_repo, chat_repo, audit_repo, eval_score_repo, saved_conv_repo


@pytest.fixture(autouse=True)
def _state_repo():
    repo = AsyncMock()
    repo.delete_inactive_before_for_org.return_value = 0
    with patch("apex.retention_worker.ConversationStateRepository", return_value=repo):
        yield repo


# ── tests ─────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_deletes_only_with_configured_days():
    org_id = uuid4()
    policy = _make_policy(org_id=org_id, conv_days=30, audit_days=90, eval_days=60)
    session = _make_session([policy])

    retention_repo, chat_repo, audit_repo, eval_score_repo, saved_conv_repo = _patch_repos([policy])

    with (
        patch("apex.retention_worker.RetentionPolicyRepository", return_value=retention_repo),
        patch("apex.retention_worker.ChatEventRepository", return_value=chat_repo),
        patch("apex.retention_worker.AuditLogRepository", return_value=audit_repo),
        patch("apex.retention_worker.EvaluationScoreRepository", return_value=eval_score_repo),
        patch("apex.retention_worker.SavedConversationRepository", return_value=saved_conv_repo),
    ):
        result = await run_once(session)

    assert org_id in result
    chat_repo.delete_older_than.assert_awaited_once()
    audit_repo.delete_older_than.assert_awaited_once()
    eval_score_repo.delete_older_than.assert_awaited_once()
    saved_conv_repo.delete_older_than.assert_awaited_once()

    # cutoff is roughly now - 30d for conversations
    called_cutoff = chat_repo.delete_older_than.call_args.args[1]
    expected = datetime.now(timezone.utc) - timedelta(days=30)
    assert abs((called_cutoff - expected).total_seconds()) < 5


@pytest.mark.asyncio
async def test_none_field_skipped():
    """retain_eval_scores_days=None → eval repos never called."""
    policy = _make_policy(conv_days=30, eval_days=None, audit_days=None)
    session = _make_session([policy])

    retention_repo, chat_repo, audit_repo, eval_score_repo, saved_conv_repo = _patch_repos([policy])

    with (
        patch("apex.retention_worker.RetentionPolicyRepository", return_value=retention_repo),
        patch("apex.retention_worker.ChatEventRepository", return_value=chat_repo),
        patch("apex.retention_worker.AuditLogRepository", return_value=audit_repo),
        patch("apex.retention_worker.EvaluationScoreRepository", return_value=eval_score_repo),
        patch("apex.retention_worker.SavedConversationRepository", return_value=saved_conv_repo),
    ):
        await run_once(session)

    eval_score_repo.delete_older_than.assert_not_awaited()
    saved_conv_repo.delete_older_than.assert_not_awaited()
    audit_repo.delete_older_than.assert_not_awaited()
    chat_repo.delete_older_than.assert_awaited_once()


@pytest.mark.asyncio
async def test_disabled_org_skipped():
    """list_enabled returns [] when no orgs have enabled=True → no deletes."""
    session = _make_session([])

    retention_repo = AsyncMock()
    retention_repo.list_enabled.return_value = []
    audit_repo = AsyncMock()

    with (
        patch("apex.retention_worker.RetentionPolicyRepository", return_value=retention_repo),
        patch("apex.retention_worker.AuditLogRepository", return_value=audit_repo),
    ):
        result = await run_once(session)

    assert result == {}
    audit_repo.create.assert_not_awaited()


@pytest.mark.asyncio
async def test_audit_row_written_with_counts():
    org_id = uuid4()
    policy = _make_policy(org_id=org_id, conv_days=30)
    session = _make_session([policy])

    retention_repo, chat_repo, audit_repo, eval_score_repo, saved_conv_repo = _patch_repos(
        [policy], conv_deleted=7
    )

    with (
        patch("apex.retention_worker.RetentionPolicyRepository", return_value=retention_repo),
        patch("apex.retention_worker.ChatEventRepository", return_value=chat_repo),
        patch("apex.retention_worker.AuditLogRepository", return_value=audit_repo),
        patch("apex.retention_worker.EvaluationScoreRepository", return_value=eval_score_repo),
        patch("apex.retention_worker.SavedConversationRepository", return_value=saved_conv_repo),
    ):
        await run_once(session)

    audit_repo.create.assert_awaited_once()
    kwargs = audit_repo.create.call_args.kwargs
    assert kwargs["action"] == "retention.purged"
    assert kwargs["resource_type"] == "organization"
    assert kwargs["user_email"] == "system:retention"
    assert kwargs["payload"]["counts"]["chat_events"] == 7


@pytest.mark.asyncio
async def test_one_org_failure_is_raised_after_all_orgs_are_processed():
    """Exception purging org A still processes org B, then the job fails so it retries."""
    org_a = uuid4()
    org_b = uuid4()
    policy_a = _make_policy(org_id=org_a, conv_days=30)
    policy_b = _make_policy(org_id=org_b, conv_days=30)

    session = _make_session([policy_a, policy_b])

    retention_repo = AsyncMock()
    retention_repo.list_enabled.return_value = [policy_a, policy_b]

    chat_repo = AsyncMock()
    chat_repo.delete_older_than.side_effect = [RuntimeError("db error"), 3]

    audit_repo = AsyncMock()
    audit_repo.delete_older_than.return_value = 0

    with (
        patch("apex.retention_worker.RetentionPolicyRepository", return_value=retention_repo),
        patch("apex.retention_worker.ChatEventRepository", return_value=chat_repo),
        patch("apex.retention_worker.AuditLogRepository", return_value=audit_repo),
        patch("apex.retention_worker.EvaluationScoreRepository", return_value=AsyncMock()),
        patch("apex.retention_worker.SavedConversationRepository", return_value=AsyncMock()),
    ):
        with pytest.raises(RuntimeError, match="1 org"):
            await run_once(session)

    assert chat_repo.delete_older_than.await_count == 2
    audit_repo.create.assert_awaited_once()
    assert audit_repo.create.await_args.kwargs["organization_id"] == org_b
    session.rollback.assert_awaited_once()


@pytest.mark.asyncio
async def test_conversation_states_purged_for_policy_org_only():
    org_id = uuid4()
    policy = _make_policy(org_id=org_id, conv_days=30)
    session = _make_session([policy])
    retention_repo, chat_repo, audit_repo, *_ = _patch_repos([policy])
    state_repo = AsyncMock()
    state_repo.delete_inactive_before_for_org.return_value = 4

    with (
        patch("apex.retention_worker.RetentionPolicyRepository", return_value=retention_repo),
        patch("apex.retention_worker.ChatEventRepository", return_value=chat_repo),
        patch("apex.retention_worker.AuditLogRepository", return_value=audit_repo),
        patch("apex.retention_worker.ConversationStateRepository", return_value=state_repo),
    ):
        result = await run_once(session)

    assert result[org_id]["conversation_states"] == 4
    args = state_repo.delete_inactive_before_for_org.call_args.args
    assert args[0] == org_id
    assert abs((args[1] - (datetime.now(timezone.utc) - timedelta(days=30))).total_seconds()) < 5
