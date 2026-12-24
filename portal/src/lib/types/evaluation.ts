export interface RunListItem {
  id: string
  name: string | null
  scope_type: string
  status: string
  score_count: number
  error_message: string | null
  created_at: string
  updated_at: string
}

export interface RunDetail {
  id: string
  name: string | null
  scope_type: string
  status: string
  score_count: number
  error_message: string | null
  organization_id: string
  agent_id: string | null
  judge_config_id: string | null
  created_at: string
  updated_at: string
}

export interface ScoreResponse {
  id: string
  run_id: string
  conversation_id: string
  turn_index: number
  scores: Record<string, number>
  raw_judge_output: string | null
  human_score: number | null
  human_comment: string | null
  human_reviewed_at: string | null
  saved_conversation_id: string | null
  created_at: string
}

export interface HumanScoreRequest {
  score: number
  comment?: string | null
}

export interface ListRunsResponse {
  items: RunListItem[]
  total: number
  skip: number
  limit: number
}

export interface ListScoresResponse {
  run_id: string
  items: ScoreResponse[]
  total: number
  skip: number
  limit: number
}

// --- Judge configs (Plan A.2) ---

export interface JudgeConfig {
  id: string
  name: string
  prompt_template: string
  rubric: Record<string, unknown> | null
  model_ref_id: string
  organization_id: string
  created_at: string
  updated_at: string
}

export interface JudgeConfigCreate {
  name: string
  prompt_template: string
  rubric?: Record<string, unknown> | null
  model_ref_id: string
}

export interface JudgeConfigUpdate {
  name?: string
  prompt_template?: string
  rubric?: Record<string, unknown> | null
  model_ref_id?: string
}

export interface ListJudgeConfigsResponse {
  items: JudgeConfig[]
  total: number
  skip: number
  limit: number
}

// --- Saved conversations (Plan B.2) ---

export interface SavedConversation {
  id: string
  organization_id: string
  conversation_id: string
  user_id: string
  label: string
  agent_id: string | null
  message_count: number | null
  messages?: Array<{ role: string; content: unknown; tool_calls?: unknown[] }> | null
  created_at: string
  updated_at: string
}

export interface SaveConversationRequest {
  conversation_id: string
  label: string
  agent_id?: string | null
}

export interface ListSavedConversationsResponse {
  items: SavedConversation[]
  total: number
  skip: number
  limit: number
}

// --- Create run (Part C) ---

export interface CreateRunResponse {
  run_id: string
}

// --- Score trends ---

export interface ScoreTrendPoint {
  date: string
  agent_id: string | null
  agent_name: string | null
  avg_score: number
  score_count: number
}

export interface TrendsResponse {
  data_points: ScoreTrendPoint[]
}

// --- Test suites ---

export interface TestSuite {
  id: string
  name: string
  organization_id: string
  agent_id: string | null
  saved_conversation_ids: string[]
  created_at: string
  updated_at: string
}

export interface ListTestSuitesResponse {
  items: TestSuite[]
  total: number
  skip: number
  limit: number
}

export interface TestSuiteCreate {
  name: string
  agent_id?: string | null
  saved_conversation_ids: string[]
}

export interface TestSuiteUpdate {
  name?: string
  agent_id?: string | null
  saved_conversation_ids?: string[]
}

export interface SuiteRunListItem {
  id: string
  name: string | null
  status: string
  score_count: number
  error_message: string | null
  created_at: string
}

export interface SuiteCompareItem {
  saved_conversation_id: string
  label: string
  baseline_avg_score: number | null
  new_avg_score: number | null
  delta: number | null
}

export interface SuiteCompareResponse {
  suite_id: string
  baseline_run_id: string
  new_run_id: string
  items: SuiteCompareItem[]
  baseline_overall: number | null
  new_overall: number | null
  overall_delta: number | null
}

// --- Weak spot clustering ---

export interface WeakSpotItem {
  score_id: string
  saved_conversation_id: string
  label: string
  avg_score: number
  preview_text: string
}

export interface WeakSpotCluster {
  cluster_id: number
  size: number
  avg_score: number
  theme: string
  items: WeakSpotItem[]
}

export interface WeakSpotResponse {
  clusters: WeakSpotCluster[]
  total_weak_scores: number
  threshold: number
  note: string | null
}
