"""Evaluation run and score API schemas."""

from typing import Any, Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from apex.services.agent_overlay import TARGET_SAVED, parse_target


# --- Judge config (stored configs for evaluation judge) ---


class JudgeConfigCreate(BaseModel):
    """Request body for POST /evaluation/judge-configs."""

    name: str = Field(..., min_length=1, max_length=255, description="Display name for this judge config")
    prompt_template: str = Field(
        ...,
        description="Judge prompt template (placeholders: {{ user_message }}, {{ agent_response }}, {{ rubric }}, {{ tool_calls }})",
    )
    rubric: Optional[dict[str, Any]] = Field(
        None,
        description="Rubric/dimensions to score (e.g. {\"accuracy\": \"1-5\", \"tone\": \"1-5\"})",
    )
    model_ref_id: UUID = Field(
        ...,
        description="Model reference for the judge LLM (must belong to your organization)",
    )


class JudgeConfigUpdate(BaseModel):
    """Request body for PATCH /evaluation/judge-configs/{id}."""

    name: Optional[str] = Field(None, min_length=1, max_length=255)
    prompt_template: Optional[str] = None
    rubric: Optional[dict[str, Any]] = None
    model_ref_id: Optional[UUID] = None


class JudgeConfigResponse(BaseModel):
    """Response for judge config get/list."""

    id: UUID
    name: str
    prompt_template: str
    rubric: Optional[dict[str, Any]] = None
    model_ref_id: UUID
    organization_id: UUID
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True


class ListJudgeConfigsResponse(BaseModel):
    """Paginated list of judge configs."""

    items: list[JudgeConfigResponse]
    total: int
    skip: int
    limit: int


# --- Saved conversations (bookmarks for evaluation) ---


class SaveConversationRequest(BaseModel):
    """Request body for POST /evaluation/saved-conversations (persist conversation for evaluation)."""

    conversation_id: UUID = Field(
        ...,
        description="ID of the conversation to save (must exist in Redis for the current user)",
    )
    label: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Label for this saved conversation",
    )
    agent_id: Optional[UUID] = Field(
        None,
        description="Optional agent ID associated with this conversation",
    )


class SavedConversationResponse(BaseModel):
    """Response for saved conversation get/list."""

    id: UUID
    organization_id: UUID
    conversation_id: UUID
    user_id: UUID
    label: str
    agent_id: Optional[UUID] = None
    message_count: Optional[int] = None
    messages: Optional[list[dict]] = None
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True


class ListSavedConversationsResponse(BaseModel):
    """Paginated list of saved conversations."""

    items: list[SavedConversationResponse]
    total: int
    skip: int
    limit: int


# --- Inline judge (for create run without stored config) ---


class InlineJudgeConfig(BaseModel):
    """Inline judge config when not using a stored judge_config_id."""

    prompt_template: Optional[str] = Field(
        None,
        description="Judge prompt template (placeholders: {{ user_message }}, {{ agent_response }}, {{ rubric }}, {{ tool_calls }})",
    )
    rubric: Optional[dict[str, Any]] = Field(
        None,
        description="Rubric/dimensions to score (e.g. {\"accuracy\": \"1-5\", \"tone\": \"1-5\"})",
    )
    model_ref_id: Optional[UUID] = Field(
        None,
        description="Model reference for judge LLM; required when using inline_judge_config",
    )


class CreateRunRequest(BaseModel):
    """Request body for POST /evaluation/runs."""

    name: Optional[str] = Field(None, max_length=255, description="Optional display name for this run")
    scope_type: str = Field(
        ...,
        description="Scope type: 'single', 'batch', or 'conversation' (whole conversation)",
    )
    scope_payload: dict[str, Any] = Field(
        ...,
        description="Scope payload. Single: { conversation_id, user_id?, turn_index?, inline? }. Batch: { items: [...] }. Conversation: { conversation_id, user_id }.",
    )
    judge_config_id: Optional[UUID] = Field(
        None,
        description="ID of a stored evaluation judge config; mutually exclusive with inline_judge_config",
    )
    inline_judge_config: Optional[InlineJudgeConfig] = Field(
        None,
        description="Inline judge config when not using judge_config_id",
    )
    agent_id: Optional[UUID] = Field(
        None,
        description="Optional agent ID to associate with this run",
    )


class CreateRunResponse(BaseModel):
    """Response for POST /evaluation/runs."""

    run_id: UUID = Field(..., description="Created evaluation run ID")


class RunDetailResponse(BaseModel):
    """Run status and summary for GET /evaluation/runs/{run_id}."""

    id: UUID
    name: Optional[str] = None
    scope_type: str
    status: str = Field(..., description="pending | running | completed | failed")
    score_count: int = Field(..., description="Number of scores for this run")
    error_message: Optional[str] = None
    organization_id: UUID
    agent_id: Optional[UUID] = None
    judge_config_id: Optional[UUID] = None
    target: Optional[str] = None
    agent_version_number: Optional[int] = None
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True


class RunListItem(BaseModel):
    """Run summary for list endpoint."""

    id: UUID
    name: Optional[str] = None
    scope_type: str
    status: str
    score_count: int
    error_message: Optional[str] = None
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True


class HumanScoreRequest(BaseModel):
    """Request body for POST /evaluation/runs/{run_id}/scores/{score_id}/human."""

    score: float = Field(..., description="Human-assigned score for this turn")
    comment: Optional[str] = Field(None, description="Optional comment from the reviewer")


class ScoreResponse(BaseModel):
    """One score for GET /evaluation/runs/{run_id}/scores."""

    id: UUID
    run_id: UUID
    conversation_id: UUID
    turn_index: int
    scores: dict[str, float | int] = Field(..., description="Dimension scores from judge")
    raw_judge_output: Optional[str] = None
    human_score: Optional[float] = None
    human_comment: Optional[str] = None
    human_reviewed_at: Optional[str] = None
    saved_conversation_id: Optional[UUID] = None
    replayed_messages: Optional[list[dict[str, Any]]] = Field(
        None, description="Transcript the target produced when the run replayed the conversation"
    )
    created_at: str

    class Config:
        from_attributes = True


class ListScoresResponse(BaseModel):
    """Paginated scores for a run."""

    run_id: UUID
    items: list[ScoreResponse]
    total: int
    skip: int
    limit: int


class ListRunsResponse(BaseModel):
    """Paginated list of runs."""

    items: list[RunListItem]
    total: int
    skip: int
    limit: int


# --- Score trends ---


class ScoreTrendPoint(BaseModel):
    """One aggregated data point: average score for one agent on one day."""

    date: str = Field(..., description="ISO date string (YYYY-MM-DD)")
    agent_id: Optional[str] = None
    agent_name: Optional[str] = None
    avg_score: float = Field(..., description="Average score across all dimensions and runs on this day")
    score_count: int = Field(..., description="Number of scored items contributing to this average")


class TrendsResponse(BaseModel):
    """Score trends for GET /evaluation/trends."""

    data_points: list[ScoreTrendPoint]


# --- Test suites ---


class TestSuiteCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    agent_id: Optional[UUID] = None
    saved_conversation_ids: list[UUID] = Field(default_factory=list)
    run_on_change: bool = Field(
        False, description="Queue a run when the agent's draft or knowledge changes"
    )


class TestSuiteUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    agent_id: Optional[UUID] = None
    saved_conversation_ids: Optional[list[UUID]] = None
    run_on_change: Optional[bool] = None

    @model_validator(mode="after")
    def _no_null_for_required_fields(self) -> "TestSuiteUpdate":
        """Omit a field to keep it; an explicit null is not a value for these (agent_id may be null)."""
        nulled = [
            f
            for f in ("name", "saved_conversation_ids", "run_on_change")
            if f in self.model_fields_set and getattr(self, f) is None
        ]
        if nulled:
            raise ValueError(f"{', '.join(nulled)} cannot be null; omit the field to keep it")
        return self


class TestSuiteResponse(BaseModel):
    id: UUID
    name: str
    organization_id: UUID
    agent_id: Optional[UUID] = None
    saved_conversation_ids: list[UUID]
    run_on_change: bool = False
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True


class ListTestSuitesResponse(BaseModel):
    items: list[TestSuiteResponse]
    total: int
    skip: int
    limit: int


class RunSuiteRequest(BaseModel):
    judge_config_id: Optional[UUID] = None
    inline_judge_config: Optional[InlineJudgeConfig] = None
    name: Optional[str] = Field(None, max_length=255)
    target: str = Field(
        "live",
        description="live | draft | version:N ask the agent again; saved re-judges the saved answers",
    )

    @field_validator("target")
    @classmethod
    def _valid_target(cls, v: str) -> str:
        if v != TARGET_SAVED:
            parse_target(v)
        return v


class SuiteRunListItem(BaseModel):
    id: UUID
    name: Optional[str] = None
    status: str
    score_count: int
    target: Optional[str] = None
    agent_version_number: Optional[int] = None
    error_message: Optional[str] = None
    created_at: str


class SuiteCompareItem(BaseModel):
    saved_conversation_id: str
    label: str
    baseline_avg_score: Optional[float] = None
    new_avg_score: Optional[float] = None
    delta: Optional[float] = None


class SuiteCompareResponse(BaseModel):
    suite_id: str
    baseline_run_id: str
    new_run_id: str
    items: list[SuiteCompareItem]
    baseline_overall: Optional[float] = None
    new_overall: Optional[float] = None
    overall_delta: Optional[float] = None


# --- Weak spot clustering ---


class WeakSpotItem(BaseModel):
    score_id: UUID
    saved_conversation_id: UUID
    label: str
    avg_score: float
    preview_text: str


class WeakSpotCluster(BaseModel):
    cluster_id: int
    size: int
    avg_score: float
    theme: str
    items: list[WeakSpotItem]


class WeakSpotResponse(BaseModel):
    clusters: list[WeakSpotCluster]
    total_weak_scores: int
    threshold: float
    note: Optional[str] = None


# --- Checks (pass/fail gate) ---


class CheckRequest(BaseModel):
    """Body of POST /evaluation/test-suites/{id}/check."""

    target: str = Field(..., description="draft | version:N | live; the config under test")
    baseline_run_id: Optional[UUID] = Field(
        None, description="Compare with this run of the suite; default is a fresh live run"
    )
    max_drop: float = Field(0.3, ge=0.0, description="Largest allowed fall of the overall score")
    min_score: Optional[float] = Field(None, ge=0.0, description="Lowest allowed overall score")
    max_regressed_items: Optional[int] = Field(
        None, ge=0, description="Most items allowed to fall by more than max_drop"
    )
    judge_config_id: Optional[UUID] = Field(
        None, description="Default: the judge of the baseline or latest run of the suite"
    )
    inline_judge_config: Optional[InlineJudgeConfig] = None

    @field_validator("target")
    @classmethod
    def _replay_target(cls, v: str) -> str:
        if v == TARGET_SAVED:
            raise ValueError("a check replays the agent; target cannot be 'saved'")
        parse_target(v)
        return v


class CheckCreated(BaseModel):
    check_id: UUID
    target_run_id: UUID
    baseline_run_id: UUID


class CheckItem(BaseModel):
    saved_conversation_id: UUID
    label: str
    baseline_avg_score: Optional[float] = None
    new_avg_score: Optional[float] = None
    delta: Optional[float] = None
    baseline_answer: Optional[str] = None
    new_answer: Optional[str] = None
    regressed: bool
    errored: bool = False
    error: Optional[str] = Field(
        None, description="error of the run that lacks this item's score (errored items only)"
    )


class CheckResponse(BaseModel):
    id: UUID
    suite_id: UUID
    target: str
    target_run_id: UUID
    baseline_run_id: UUID
    status: str = Field(description="running | completed | failed")
    passed: Optional[bool] = Field(None, description="null while running")
    baseline_overall: Optional[float] = None
    new_overall: Optional[float] = None
    delta: Optional[float] = None
    reasons: list[str] = Field(default_factory=list)
    error: Optional[str] = None
    items: list[CheckItem] = Field(default_factory=list)
    regressed_items: list[CheckItem] = Field(default_factory=list)
    errored_items: list[CheckItem] = Field(
        default_factory=list, description="items with no score on one side; they fail the gate"
    )


# --- Fix suggester ---


class ImprovementRequest(BaseModel):
    """Body of POST /evaluation/improvements: the items of one weak-spot cluster."""

    agent_id: UUID
    score_ids: list[UUID] = Field(..., min_length=1, max_length=20)
    judge_config_id: Optional[UUID] = Field(
        None, description="Model that writes the suggestion; default: the org's first judge config"
    )
    theme: Optional[str] = Field(
        None, min_length=1, max_length=120, description="Suite name suffix; default: first user message"
    )


class ImprovementResponse(BaseModel):
    diagnosis: str
    kind: str = Field(description="prompt | knowledge | both")
    instructions: Optional[str] = None
    missing_topics: list[str]
    rationale: str
    draft_saved: bool = Field(description="True when instructions were written to the agent's draft")
    suite_id: UUID
    check_id: Optional[UUID] = Field(None, description="Check of the draft on the weak-spot suite")
    based_on_draft: bool = Field(False, description="True when the suggestion rewrote the agent's existing draft instead of the live instructions")
