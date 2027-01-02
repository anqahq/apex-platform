"""Single wiring of ``CheckService`` and ``RunOnChange`` for the API and the job worker."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from apex.jobs.enqueue import enqueue_evaluation_run
from apex.repositories.agent_repository import AgentRepository
from apex.repositories.agent_version_repository import AgentVersionRepository
from apex.repositories.connection_repository import ConnectionRepository
from apex.repositories.evaluation_repository import (
    EvaluationCheckRepository,
    EvaluationJudgeConfigRepository,
    EvaluationRunRepository,
    EvaluationScoreRepository,
    SavedConversationRepository,
    TestSuiteRepository,
)
from apex.repositories.model_ref_repository import ModelRefRepository
from apex.repositories.tool_repository import ToolRepository
from apex.runtime.contract import AgentRuntime
from apex.services.agent_overlay import AgentConfigResolver
from apex.services.check_service import CheckService
from apex.services.evaluation_catalog_service import EvaluationCatalogService
from apex.services.evaluation_service import EvaluationService
from apex.services.run_on_change import RunOnChange
from apex.services.webhook_wiring import build_webhook_service


def build_check_service(session: AsyncSession, runtime: AgentRuntime) -> CheckService:
    run_repo = EvaluationRunRepository(session)
    score_repo = EvaluationScoreRepository(session)
    model_ref_repo = ModelRefRepository(session)
    catalog = EvaluationCatalogService(
        judge_repo=EvaluationJudgeConfigRepository(session),
        saved_repo=SavedConversationRepository(session),
        suite_repo=TestSuiteRepository(session),
        run_repo=run_repo,
        score_repo=score_repo,
        model_ref_repo=model_ref_repo,
        agent_repo=AgentRepository(session),
    )
    resolver = AgentConfigResolver(
        agent_repo=AgentRepository(session),
        model_ref_repo=model_ref_repo,
        tool_repo=ToolRepository(session),
        version_repo=AgentVersionRepository(session),
    )
    eval_svc = EvaluationService(
        run_repo=run_repo,
        score_repo=score_repo,
        runtime=runtime,
        connection_repo=ConnectionRepository(session),
    )
    return CheckService(
        check_repo=EvaluationCheckRepository(session),
        catalog=catalog,
        resolver=resolver,
        eval_svc=eval_svc,
        enqueue_run=lambda run_id, org_id: enqueue_evaluation_run(session, run_id, org_id),
        webhooks=build_webhook_service(session),
    )


def build_run_on_change(session: AsyncSession) -> RunOnChange:
    return RunOnChange(TestSuiteRepository(session), ToolRepository(session), session)
