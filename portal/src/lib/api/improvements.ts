import { apiClient } from "./client"
import type { Agent } from "@/lib/types/agent"

export type ImprovementKind = "prompt" | "knowledge" | "both"

export interface ImprovementRequest {
  agent_id: string
  score_ids: string[]
  theme?: string
}

export interface ImprovementResponse {
  diagnosis: string
  kind: ImprovementKind
  instructions: string | null
  missing_topics: string[]
  rationale: string
  draft_saved: boolean
  suite_id: string
  check_id: string | null
  based_on_draft: boolean
}

export interface AgentDraft {
  system_message: string | null
  model_ref_id: string
  tool_ids: string[]
  knowledge_base_ids: string[]
  guardrail_config: Record<string, unknown> | null
  pii_config: Record<string, unknown> | null
  max_iterations: number
  temperature: number | null
  max_tokens: number | null
  config: Record<string, unknown> | null
}

/** What PUT /agents/{id}/draft accepts: keys left out keep the live value. */
export type AgentDraftInput = Partial<AgentDraft> & {
  model_ref_id: string
  name?: string
  description?: string
  self_querying_enabled?: boolean
  accepted_mime_types?: string[] | null
}

export const improvementsApi = {
  suggest: (data: ImprovementRequest) =>
    apiClient.post<ImprovementResponse>("/evaluation/improvements", data),
}

export const agentDraftsApi = {
  get: (agentId: string) => apiClient.get<AgentDraft>(`/agents/${agentId}/draft`),
  put: (agentId: string, draft: AgentDraftInput) =>
    apiClient.put<AgentDraft>(`/agents/${agentId}/draft`, draft),
  ship: (agentId: string, note?: string) =>
    apiClient.post<Agent>(`/agents/${agentId}/draft/ship`, note ? { note } : {}),
  discard: (agentId: string) => apiClient.delete(`/agents/${agentId}/draft`),
}

/** The draft currently stored for an agent, or null when there is none (404). */
export async function fetchAgentDraft(agentId: string): Promise<AgentDraft | null> {
  try {
    return (await agentDraftsApi.get(agentId)).data
  } catch (error) {
    if ((error as { response?: { status?: number } }).response?.status === 404) return null
    throw error
  }
}

/** Draft config built from the live agent with the given instructions. */
export function draftFromAgent(agent: Agent, systemMessage: string): AgentDraftInput {
  return {
    system_message: systemMessage,
    model_ref_id: agent.model_ref_id,
    tool_ids: agent.tools.map((t) => t.id),
    knowledge_base_ids: agent.knowledge_base_ids ?? [],
    guardrail_config: (agent.guardrail_config as Record<string, unknown> | null) ?? null,
    pii_config: (agent.pii_config as Record<string, unknown> | null) ?? null,
    max_iterations: agent.max_iterations,
    temperature: agent.temperature ?? null,
    max_tokens: agent.max_tokens ?? null,
    ...(agent.config ? { config: agent.config } : {}),
  }
}
