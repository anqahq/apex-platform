"""Dependencies for the agents routes."""

from typing import Annotated
from uuid import UUID

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import get_current_principal, require_permission
from apex.api.v1.evaluation_providers import get_org_id
from apex.core.database import get_db
from apex.repositories.agent_public_token_repository import AgentPublicTokenRepository
from apex.repositories.agent_repository import AgentRepository
from apex.repositories.agent_version_repository import AgentVersionRepository
from apex.repositories.evaluation_repository import (
    EvaluationJudgeConfigRepository,
    SavedConversationRepository,
    TestSuiteRepository,
)
from apex.repositories.model_ref_repository import ModelRefRepository
from apex.repositories.tool_repository import AgentToolRepository, ToolRepository
from apex.services.agent_public_token_service import AgentPublicTokenService
from apex.services.agent_service import AgentService
from apex.services.manifest_service import ManifestService
from apex.services.webhook_service import WebhookService
from apex.services.webhook_wiring import build_webhook_service


def get_agent_service(db: AsyncSession = Depends(get_db)) -> AgentService:
    return AgentService(
        agent_repo=AgentRepository(db),
        tool_repo=ToolRepository(db),
        agent_tool_repo=AgentToolRepository(db),
        model_ref_repo=ModelRefRepository(db),
        version_repo=AgentVersionRepository(db),
    )


def get_manifest_service(
    db: AsyncSession = Depends(get_db),
    agents: AgentService = Depends(get_agent_service),
) -> ManifestService:
    return ManifestService(
        agents=agents,
        agent_repo=AgentRepository(db),
        tool_repo=ToolRepository(db),
        model_ref_repo=ModelRefRepository(db),
        judge_repo=EvaluationJudgeConfigRepository(db),
        saved_repo=SavedConversationRepository(db),
        suite_repo=TestSuiteRepository(db),
    )


def get_webhook_service(db: AsyncSession = Depends(get_db)) -> WebhookService:
    return build_webhook_service(db)


def get_public_token_service(db: AsyncSession = Depends(get_db)) -> AgentPublicTokenService:
    return AgentPublicTokenService(AgentRepository(db), AgentPublicTokenRepository(db))


def get_user_id(principal: dict = Depends(get_current_principal)) -> UUID | None:
    sub = principal.get("sub")
    return UUID(sub) if sub else None


AgentServiceDep = Annotated[AgentService, Depends(get_agent_service)]
ManifestServiceDep = Annotated[ManifestService, Depends(get_manifest_service)]
WebhookServiceDep = Annotated[WebhookService, Depends(get_webhook_service)]
PublicTokenServiceDep = Annotated[AgentPublicTokenService, Depends(get_public_token_service)]
Principal = Annotated[dict, Depends(get_current_principal)]
AgentEditor = Annotated[dict, Depends(require_permission("agents:edit"))]
OrgId = Annotated[UUID, Depends(get_org_id)]
UserId = Annotated[UUID | None, Depends(get_user_id)]
