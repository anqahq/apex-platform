import { apiClient } from "./client"
import type {
  RunDetail,
  RunListItem,
  ListRunsResponse,
  ListScoresResponse,
  ScoreResponse,
  HumanScoreRequest,
  JudgeConfig,
  JudgeConfigCreate,
  JudgeConfigUpdate,
  ListJudgeConfigsResponse,
  SavedConversation,
  SaveConversationRequest,
  ListSavedConversationsResponse,
  CreateRunResponse,
  TrendsResponse,
  TestSuite,
  ListTestSuitesResponse,
  TestSuiteCreate,
  TestSuiteUpdate,
  SuiteRunListItem,
  SuiteCompareResponse,
  WeakSpotResponse,
} from "@/lib/types/evaluation"

export const evaluationApi = {
  listRuns: (params?: {
    status?: string
    created_after?: string
    created_before?: string
    skip?: number
    limit?: number
  }) => {
    const searchParams = new URLSearchParams()
    if (params?.status) searchParams.set("status", params.status)
    if (params?.created_after) searchParams.set("created_after", params.created_after)
    if (params?.created_before) searchParams.set("created_before", params.created_before)
    if (params?.skip != null) searchParams.set("skip", String(params.skip))
    if (params?.limit != null) searchParams.set("limit", String(params.limit))
    const query = searchParams.toString()
    return apiClient.get<ListRunsResponse>(`/evaluation/runs${query ? `?${query}` : ""}`)
  },

  getRun: (runId: string) =>
    apiClient.get<RunDetail>(`/evaluation/runs/${runId}`),

  listScores: (runId: string, params?: { skip?: number; limit?: number }) => {
    const searchParams = new URLSearchParams()
    if (params?.skip != null) searchParams.set("skip", String(params.skip))
    if (params?.limit != null) searchParams.set("limit", String(params.limit))
    const query = searchParams.toString()
    return apiClient.get<ListScoresResponse>(
      `/evaluation/runs/${runId}/scores${query ? `?${query}` : ""}`
    )
  },

  /** Submit human score and optional comment for a score (Phase 2.2). */
  submitHumanScore: (runId: string, scoreId: string, body: HumanScoreRequest) =>
    apiClient.post<ScoreResponse>(
      `/evaluation/runs/${runId}/scores/${scoreId}/human`,
      body
    ),

  // Judge configs (Plan A.2)
  listJudgeConfigs: (params?: { skip?: number; limit?: number }) => {
    const searchParams = new URLSearchParams()
    if (params?.skip != null) searchParams.set("skip", String(params.skip))
    if (params?.limit != null) searchParams.set("limit", String(params.limit))
    const query = searchParams.toString()
    return apiClient.get<ListJudgeConfigsResponse>(
      `/evaluation/judge-configs${query ? `?${query}` : ""}`
    )
  },
  getJudgeConfig: (id: string) =>
    apiClient.get<JudgeConfig>(`/evaluation/judge-configs/${id}`),
  createJudgeConfig: (data: JudgeConfigCreate) =>
    apiClient.post<JudgeConfig>("/evaluation/judge-configs", data),
  updateJudgeConfig: (id: string, data: JudgeConfigUpdate) =>
    apiClient.patch<JudgeConfig>(`/evaluation/judge-configs/${id}`, data),
  deleteJudgeConfig: (id: string) =>
    apiClient.delete(`/evaluation/judge-configs/${id}`),

  // Saved conversations (Plan B.2)
  listSavedConversations: (params?: { skip?: number; limit?: number }) => {
    const searchParams = new URLSearchParams()
    if (params?.skip != null) searchParams.set("skip", String(params.skip))
    if (params?.limit != null) searchParams.set("limit", String(params.limit))
    const query = searchParams.toString()
    return apiClient.get<ListSavedConversationsResponse>(
      `/evaluation/saved-conversations${query ? `?${query}` : ""}`
    )
  },
  getSavedConversation: (id: string) =>
    apiClient.get<SavedConversation>(`/evaluation/saved-conversations/${id}`),
  persistConversation: (body: SaveConversationRequest) =>
    apiClient.post<SavedConversation>("/evaluation/saved-conversations", body),

  // Create run (Part C)
  createRun: (body: {
    name?: string
    scope_type: string
    scope_payload: Record<string, unknown>
    judge_config_id: string
    agent_id?: string | null
  }) => apiClient.post<CreateRunResponse>("/evaluation/runs", body),

  getTrends: (days?: number) => {
    const query = days != null ? `?days=${days}` : ""
    return apiClient.get<TrendsResponse>(`/evaluation/trends${query}`)
  },

  // Test suites
  listTestSuites: (params?: { skip?: number; limit?: number }) => {
    const q = new URLSearchParams()
    if (params?.skip != null) q.set("skip", String(params.skip))
    if (params?.limit != null) q.set("limit", String(params.limit))
    const qs = q.toString()
    return apiClient.get<ListTestSuitesResponse>(`/evaluation/test-suites${qs ? `?${qs}` : ""}`)
  },
  createTestSuite: (body: TestSuiteCreate) =>
    apiClient.post<TestSuite>("/evaluation/test-suites", body),
  updateTestSuite: (id: string, body: TestSuiteUpdate) =>
    apiClient.patch<TestSuite>(`/evaluation/test-suites/${id}`, body),
  deleteTestSuite: (id: string) =>
    apiClient.delete(`/evaluation/test-suites/${id}`),
  runTestSuite: (id: string, body: { judge_config_id?: string; name?: string }) =>
    apiClient.post<{ run_id: string }>(`/evaluation/test-suites/${id}/run`, body),
  listSuiteRuns: (id: string) =>
    apiClient.get<SuiteRunListItem[]>(`/evaluation/test-suites/${id}/runs`),
  compareSuiteRuns: (id: string, newRunId: string, baselineRunId: string) =>
    apiClient.get<SuiteCompareResponse>(
      `/evaluation/test-suites/${id}/compare?new_run_id=${newRunId}&baseline_run_id=${baselineRunId}`
    ),

  getWeakSpots: (params?: {
    days?: number
    threshold?: number
    n_clusters?: number
    agent_id?: string
  }) => {
    const q = new URLSearchParams()
    if (params?.days != null) q.set("days", String(params.days))
    if (params?.threshold != null) q.set("threshold", String(params.threshold))
    if (params?.n_clusters != null) q.set("n_clusters", String(params.n_clusters))
    if (params?.agent_id) q.set("agent_id", params.agent_id)
    const qs = q.toString()
    return apiClient.get<WeakSpotResponse>(`/evaluation/weak-spots${qs ? `?${qs}` : ""}`)
  },
}
