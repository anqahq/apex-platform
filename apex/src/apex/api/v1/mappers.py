"""ORM model -> response schema mappers."""

from datetime import datetime
from uuid import UUID

from apex.api.v1.schemas.agents import (
    AgentResponse,
    AgentVersionResponse,
    PublicTokenResponse,
    ToolInfo,
)
from apex.api.v1.schemas.auth import (
    OrganizationInfo,
    SsoConfigResponse,
    TokenResponse,
    UserResponse,
)
from apex.api.v1.schemas.evaluation import (
    JudgeConfigResponse,
    RunDetailResponse,
    RunListItem,
    SavedConversationResponse,
    ScoreResponse,
    SuiteRunListItem,
    TestSuiteResponse,
)
from apex.api.v1.schemas.knowledge import DocumentResponse, KnowledgeBaseResponse
from apex.api.v1.schemas.tools import ToolResponse
from apex.models.evaluation import (
    EvaluationJudgeConfig,
    EvaluationRun,
    EvaluationScore,
    SavedConversation,
    TestSuite,
)
from apex.models.knowledge import Document as DocumentRow
from apex.models.knowledge import KnowledgeBase
from apex.models.sso import SsoConfig
from apex.models.tool import Tool
from apex.models.user import Organization, OrganizationMember, User
from apex.services.auth_service import AuthSession


def _iso(value: datetime) -> str:
    return value.isoformat()


def kb_to_response(kb: KnowledgeBase) -> KnowledgeBaseResponse:
    return KnowledgeBaseResponse(
        id=kb.id,
        name=kb.name,
        slug=kb.slug,
        description=kb.description,
        organization_id=kb.organization_id,
        metadata=kb.meta_data,
        created_at=_iso(kb.created_at),
        updated_at=_iso(kb.updated_at),
    )


def document_row_to_response(doc: DocumentRow) -> DocumentResponse:
    return DocumentResponse(
        id=doc.id,
        knowledge_base_id=doc.knowledge_base_id,
        content=doc.content,
        source=doc.source,
        chunk_index=doc.chunk_index,
        vector_id=doc.vector_id,
        metadata=doc.meta_data,
        status=doc.status,
        status_message=doc.status_message,
        created_at=_iso(doc.created_at),
        updated_at=_iso(doc.updated_at),
    )


def tool_to_response(tool: Tool, with_config: bool = True) -> ToolResponse:
    return ToolResponse(
        id=tool.id,
        name=tool.name,
        description=tool.description,
        tool_type=tool.tool_type,
        knowledge_base_id=tool.knowledge_base_id,
        config=tool.config if with_config else None,
        organization_id=tool.organization_id,
        created_at=_iso(tool.created_at),
        updated_at=_iso(tool.updated_at),
    )


def judge_config_to_response(c: EvaluationJudgeConfig) -> JudgeConfigResponse:
    return JudgeConfigResponse(
        id=c.id,
        name=c.name,
        prompt_template=c.prompt_template,
        rubric=c.rubric,
        model_ref_id=c.model_ref_id,
        organization_id=c.organization_id,
        created_at=_iso(c.created_at),
        updated_at=_iso(c.updated_at),
    )


def saved_conversation_to_response(s: SavedConversation) -> SavedConversationResponse:
    return SavedConversationResponse(
        id=s.id,
        organization_id=s.organization_id,
        conversation_id=s.conversation_id,
        user_id=s.user_id,
        label=s.label,
        agent_id=s.agent_id,
        created_at=_iso(s.created_at),
        updated_at=_iso(s.updated_at),
    )


def saved_conversation_to_detail(s: SavedConversation) -> SavedConversationResponse:
    return saved_conversation_to_list_item(s).model_copy(update={"messages": s.messages})


def saved_conversation_to_list_item(s: SavedConversation) -> SavedConversationResponse:
    return SavedConversationResponse(
        id=s.id,
        organization_id=s.organization_id,
        conversation_id=s.conversation_id,
        user_id=s.user_id,
        label=s.label,
        agent_id=s.agent_id,
        message_count=len(s.messages) if s.messages else 0,
        created_at=_iso(s.created_at),
        updated_at=_iso(s.updated_at),
    )


def run_to_detail(run: EvaluationRun, score_count: int) -> RunDetailResponse:
    return RunDetailResponse(
        id=run.id,
        name=run.name,
        scope_type=run.scope_type,
        status=run.status,
        score_count=score_count,
        error_message=run.error_message,
        organization_id=run.organization_id,
        agent_id=run.agent_id,
        judge_config_id=run.judge_config_id,
        target=run.target,
        agent_version_number=run.agent_version_number,
        created_at=_iso(run.created_at),
        updated_at=_iso(run.updated_at),
    )


def run_to_list_item(run: EvaluationRun, score_count: int) -> RunListItem:
    return RunListItem(
        id=run.id,
        name=run.name,
        scope_type=run.scope_type,
        status=run.status,
        score_count=score_count,
        error_message=run.error_message,
        created_at=_iso(run.created_at),
        updated_at=_iso(run.updated_at),
    )


def run_to_suite_item(run: EvaluationRun, score_count: int) -> SuiteRunListItem:
    return SuiteRunListItem(
        id=run.id,
        name=run.name,
        status=run.status,
        score_count=score_count,
        target=run.target,
        agent_version_number=run.agent_version_number,
        error_message=run.error_message,
        created_at=_iso(run.created_at),
    )


def score_to_response(s: EvaluationScore) -> ScoreResponse:
    return ScoreResponse(
        id=s.id,
        run_id=s.run_id,
        conversation_id=s.conversation_id,
        turn_index=s.turn_index,
        scores=s.scores,
        raw_judge_output=s.raw_judge_output,
        human_score=s.human_score,
        human_comment=s.human_comment,
        human_reviewed_at=_iso(s.human_reviewed_at) if s.human_reviewed_at else None,
        saved_conversation_id=s.saved_conversation_id,
        replayed_messages=s.replayed_messages,
        created_at=_iso(s.created_at),
    )


def suite_to_response(suite: TestSuite) -> TestSuiteResponse:
    return TestSuiteResponse(
        id=suite.id,
        name=suite.name,
        organization_id=suite.organization_id,
        agent_id=suite.agent_id,
        saved_conversation_ids=[
            UUID(s) if isinstance(s, str) else s for s in (suite.saved_conversation_ids or [])
        ],
        run_on_change=suite.run_on_change,
        created_at=_iso(suite.created_at),
        updated_at=_iso(suite.updated_at),
    )


def user_response(
    user: User,
    organization: Organization,
    member: OrganizationMember,
    permissions: list[str],
    orgs: list[OrganizationInfo],
) -> UserResponse:
    return UserResponse(
        id=str(user.id),
        email=user.email,
        name=user.name,
        is_super_admin=user.is_super_admin,
        current_org_id=str(organization.id),
        current_org_name=organization.name,
        current_role=member.role,
        permissions=permissions,
        organizations=orgs,
    )


def token_response(session: AuthSession) -> TokenResponse:
    orgs = [OrganizationInfo(**o) for o in session.orgs]
    return TokenResponse(
        access_token=session.access_token,
        refresh_token=session.refresh_token,
        user=user_response(
            session.user, session.organization, session.member, session.permissions, orgs
        ),
    )


def sso_config_response(cfg: SsoConfig) -> SsoConfigResponse:
    return SsoConfigResponse(
        id=str(cfg.id),
        organization_id=str(cfg.organization_id),
        provider=cfg.provider,
        metadata_url=cfg.metadata_url,
        has_metadata_xml=bool(cfg.metadata_xml),
        entity_id=cfg.entity_id,
        acs_url=cfg.acs_url,
        attribute_mapping=cfg.attribute_mapping,
        enabled=cfg.enabled,
        force_sso=cfg.force_sso,
    )


def _model_ref_info(agent) -> dict | None:
    model_ref = getattr(agent, "model_ref", None)
    connection = getattr(model_ref, "connection", None)
    if model_ref is None or connection is None:
        return None
    return {
        "id": model_ref.id,
        "name": model_ref.name,
        "runtime_id": model_ref.runtime_id,
        "connection": {
            "id": connection.id,
            "name": connection.name,
            "provider": connection.provider,
            "connection_type": connection.connection_type,
        },
    }


def agent_response(agent) -> AgentResponse:
    return AgentResponse(
        id=agent.id,
        name=agent.name,
        description=agent.description,
        model_ref_id=agent.model_ref_id,
        model_ref=_model_ref_info(agent),  # type: ignore[arg-type]
        system_message=agent.system_message,
        max_iterations=agent.max_iterations,
        temperature=agent.temperature,
        max_tokens=agent.max_tokens,
        config=agent.config,
        is_default=agent.is_default,
        organization_id=agent.organization_id,
        tools=[
            ToolInfo(
                id=at.tool.id,
                name=at.tool.name,
                description=at.tool.description,
                tool_type=at.tool.tool_type,
            )
            for at in agent.agent_tools
        ],
        knowledge_base_ids=[
            at.tool.knowledge_base_id
            for at in agent.agent_tools
            if at.tool.knowledge_base_id is not None
        ],
        self_querying_enabled=agent.self_querying_enabled,
        accepted_mime_types=agent.accepted_mime_types,
        created_at=_iso(agent.created_at),
        updated_at=_iso(agent.updated_at),
    )


def agent_version_response(v) -> AgentVersionResponse:
    return AgentVersionResponse(
        id=v.id,
        agent_id=v.agent_id,
        version_number=v.version_number,
        created_by_user_id=v.created_by_user_id,
        config=v.config,
        note=v.note,
        created_at=_iso(v.created_at),
    )


def public_token_response(token) -> PublicTokenResponse:
    return PublicTokenResponse(
        id=token.id,
        agent_id=token.agent_id,
        name=token.name,
        token_prefix=token.token_prefix,
        allowed_origins=token.allowed_origins or [],
        rate_limit_per_min=token.rate_limit_per_min,
        enabled=token.enabled,
        last_used_at=_iso(token.last_used_at) if token.last_used_at else None,
        revoked_at=_iso(token.revoked_at) if token.revoked_at else None,
        created_at=_iso(token.created_at),
    )
