"""Daily retention worker — purges durable data older than each org's RetentionPolicy."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from apex.repositories.audit_log_repository import AuditLogRepository
from apex.repositories.chat_event_repository import ChatEventRepository
from apex.repositories.conversation_state_repository import ConversationStateRepository
from apex.repositories.evaluation_repository import EvaluationScoreRepository, SavedConversationRepository
from apex.repositories.retention_repository import RetentionPolicyRepository

logger = logging.getLogger(__name__)


async def run_once(session: AsyncSession) -> dict[UUID, dict[str, int]]:
    """Purge all enabled org retention policies. Returns {org_id: counts} for each processed org.

    Every org is attempted; if any failed, raises at the end so the job retries with backoff."""
    repo = RetentionPolicyRepository(session)
    audit_repo = AuditLogRepository(session)
    results: dict[UUID, dict[str, int]] = {}
    failed: list[UUID] = []

    for policy in await repo.list_enabled():
        try:
            counts: dict[str, int] = {}
            now = datetime.now(timezone.utc)

            if policy.retain_conversations_days is not None:
                cutoff = now - timedelta(days=policy.retain_conversations_days)
                counts["chat_events"] = await ChatEventRepository(session).delete_older_than(
                    policy.organization_id, cutoff
                )
                counts["conversation_states"] = await ConversationStateRepository(
                    session
                ).delete_inactive_before_for_org(policy.organization_id, cutoff)

            if policy.retain_audit_logs_days is not None:
                cutoff_audit = now - timedelta(days=policy.retain_audit_logs_days)
                counts["audit_logs"] = await audit_repo.delete_older_than(
                    policy.organization_id, cutoff_audit
                )

            if policy.retain_eval_scores_days is not None:
                cutoff_eval = now - timedelta(days=policy.retain_eval_scores_days)
                counts["eval_scores"] = await EvaluationScoreRepository(session).delete_older_than(
                    policy.organization_id, cutoff_eval
                )
                counts["saved_conversations"] = await SavedConversationRepository(session).delete_older_than(
                    policy.organization_id, cutoff_eval
                )

            await audit_repo.create(
                organization_id=policy.organization_id,
                user_id=None,
                user_email="system:retention",
                action="retention.purged",
                resource_type="organization",
                resource_id=str(policy.organization_id),
                payload={"counts": counts},
            )
            await session.commit()
            results[policy.organization_id] = counts
            logger.info("Retention purge org=%s counts=%s", policy.organization_id, counts)

        except Exception:
            await session.rollback()
            logger.exception("Retention purge failed for org=%s", policy.organization_id)
            failed.append(policy.organization_id)

    if failed:
        raise RuntimeError(f"Retention purge failed for {len(failed)} org(s): {failed}")

    return results
