"""Daily retention worker — purges durable data older than each org's RetentionPolicy."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from apex.repositories.audit_log_repository import AuditLogRepository
from apex.repositories.chat_event_repository import ChatEventRepository
from apex.repositories.evaluation_repository import EvaluationScoreRepository, SavedConversationRepository
from apex.repositories.retention_repository import RetentionPolicyRepository

logger = logging.getLogger(__name__)


async def run_once(session: AsyncSession, redis: Redis) -> dict[UUID, dict[str, int]]:
    """Purge all enabled org retention policies. Returns {org_id: counts} for each processed org."""
    repo = RetentionPolicyRepository(session)
    audit_repo = AuditLogRepository(session)
    results: dict[UUID, dict[str, int]] = {}

    for policy in await repo.list_enabled():
        try:
            counts: dict[str, int] = {}
            now = datetime.now(timezone.utc)

            if policy.retain_conversations_days is not None:
                cutoff = now - timedelta(days=policy.retain_conversations_days)
                counts["chat_events"] = await ChatEventRepository(session).delete_older_than(
                    policy.organization_id, cutoff
                )
                counts["redis_keys"] = await _purge_redis_conversations(redis, cutoff)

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

    return results


async def _purge_redis_conversations(redis: Redis, cutoff: datetime) -> int:
    """SCAN for conversation-state keys and delete those last active before cutoff.

    Keys follow the format apex:{principal}:conversation:{id} (no per-org namespace).
    The 1d Redis TTL already expires most; this catches any pinned/longer-lived keys.
    """
    deleted = 0
    cursor = 0
    cutoff_iso = cutoff.isoformat()

    while True:
        cursor, keys = await redis.scan(cursor, match="apex:*:conversation:*", count=500)
        for key in keys:
            try:
                raw = await redis.get(key)
                if raw is None:
                    continue
                data = json.loads(raw)
                last_activity = data.get("metadata", {}).get("last_activity_at", "")
                if last_activity and last_activity < cutoff_iso:
                    await redis.delete(key)
                    deleted += 1
            except Exception:
                pass
        if cursor == 0:
            break

    return deleted
