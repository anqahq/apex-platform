"""FastAPI dependencies for the evaluation routes."""

from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import get_current_principal
from apex.api.providers import get_embedding_service
from apex.core.database import AsyncSessionLocal, get_db
from apex.repositories.connection_repository import ConnectionRepository
from apex.services.connection_keys import ConnectionKeyHealth
from apex.models.evaluation import EvaluationRun
from apex.repositories.evaluation_repository import (
    EvaluationJudgeConfigRepository,
    EvaluationRunRepository,
    EvaluationScoreRepository,
    SavedConversationRepository,
    TestSuiteRepository,
)
from apex.repositories.agent_repository import AgentRepository
from apex.repositories.agent_version_repository import AgentVersionRepository
from apex.repositories.model_ref_repository import ModelRefRepository
from apex.repositories.tool_repository import ToolRepository
from apex.runtime import AgentRuntime
from apex.runtime.factory import get_agent_runtime
from apex.services.agent_overlay import AgentConfigResolver
from apex.services.check_service import CheckService
from apex.services.check_wiring import build_check_service, build_run_on_change
from apex.services.run_on_change import RunOnChange
from apex.services.evaluation_catalog_service import EvaluationCatalogService
from apex.services.evaluation_service import EvaluationService
from apex.services.weak_spot_service import WeakSpotService
from apex.storage.conversation_state_store import ConversationStateStore


def get_conversation_state_store(request: Request) -> ConversationStateStore | None:
    return getattr(request.app.state, "conversation_state_store", None)


def get_required_conversation_state_store(
    store: ConversationStateStore | None = Depends(get_conversation_state_store),
) -> ConversationStateStore:
    if store is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Conversation state unavailable; cannot verify conversation",
        )
    return store


def get_org_id(principal: dict = Depends(get_current_principal)) -> UUID:
    return UUID(principal["org_id"])


def get_evaluation_catalog_service(
    db: AsyncSession = Depends(get_db),
) -> EvaluationCatalogService:
    return EvaluationCatalogService(
        judge_repo=EvaluationJudgeConfigRepository(db),
        saved_repo=SavedConversationRepository(db),
        suite_repo=TestSuiteRepository(db),
        run_repo=EvaluationRunRepository(db),
        score_repo=EvaluationScoreRepository(db),
        model_ref_repo=ModelRefRepository(db),
        agent_repo=AgentRepository(db),
    )


def get_evaluation_service(
    db: AsyncSession = Depends(get_db),
    store: ConversationStateStore | None = Depends(get_conversation_state_store),
    runtime: AgentRuntime = Depends(get_agent_runtime),
) -> EvaluationService:
    return EvaluationService(
        run_repo=EvaluationRunRepository(db),
        score_repo=EvaluationScoreRepository(db),
        conversation_state_store=store,
        runtime=runtime,
        connection_repo=ConnectionRepository(db),
        key_health=ConnectionKeyHealth(AsyncSessionLocal),
    )


def get_agent_config_resolver(db: AsyncSession = Depends(get_db)) -> AgentConfigResolver:
    return AgentConfigResolver(
        agent_repo=AgentRepository(db),
        model_ref_repo=ModelRefRepository(db),
        tool_repo=ToolRepository(db),
        version_repo=AgentVersionRepository(db),
    )


def get_check_service(
    db: AsyncSession = Depends(get_db),
    runtime: AgentRuntime = Depends(get_agent_runtime),
) -> CheckService:
    return build_check_service(db, runtime)


def get_run_on_change(db: AsyncSession = Depends(get_db)) -> RunOnChange:
    return build_run_on_change(db)


def get_weak_spot_service(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> WeakSpotService:
    return WeakSpotService(
        score_repo=EvaluationScoreRepository(db),
        embedding_service=get_embedding_service(request),
    )


async def get_owned_run(
    run_id: UUID,
    catalog: EvaluationCatalogService = Depends(get_evaluation_catalog_service),
    org_id: UUID = Depends(get_org_id),
) -> EvaluationRun:
    """The run in the path, or 404 unless it belongs to the principal's org."""
    return await catalog.get_run(run_id, org_id)


OrgId = Annotated[UUID, Depends(get_org_id)]
CatalogDep = Annotated[EvaluationCatalogService, Depends(get_evaluation_catalog_service)]
EvaluationServiceDep = Annotated[EvaluationService, Depends(get_evaluation_service)]
ResolverDep = Annotated[AgentConfigResolver, Depends(get_agent_config_resolver)]
CheckServiceDep = Annotated[CheckService, Depends(get_check_service)]
RunOnChangeDep = Annotated[RunOnChange, Depends(get_run_on_change)]
WeakSpotServiceDep = Annotated[WeakSpotService, Depends(get_weak_spot_service)]
OwnedRun = Annotated[EvaluationRun, Depends(get_owned_run)]
RequiredStore = Annotated[ConversationStateStore, Depends(get_required_conversation_state_store)]
