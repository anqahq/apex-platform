"""The ``agent.updated`` webhook event, shared by the routes that change a live agent."""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from apex.services.webhook_service import WebhookService


async def fire_agent_updated(
    webhooks: WebhookService, org_id: UUID, agent_id: UUID, name: str, changed_fields: Iterable[str]
) -> None:
    await webhooks.fire_event(
        org_id=org_id,
        event="agent.updated",
        data={"agent_id": str(agent_id), "name": name, "changed_fields": sorted(changed_fields)},
    )
