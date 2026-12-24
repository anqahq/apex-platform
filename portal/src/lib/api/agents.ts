import { apiClient } from "./client"
import type {
  Agent, AgentCreate, AgentUpdate, AgentVersion,
  Schedule, ScheduleCreate, ScheduleUpdate,
  AgentPublicToken, AgentPublicTokenCreateResponse, CreatePublicTokenRequest,
  GuardrailProviderList,
} from "@/lib/types/agent"

export const agentsApi = {
  list: () => apiClient.get<Agent[]>("/agents"),
  get: (id: string) => apiClient.get<Agent>(`/agents/${id}`),
  listGuardrailProviders: () => apiClient.get<GuardrailProviderList>("/agents/guardrail-providers"),
  getDefault: () => apiClient.get<Agent>("/agents/default"),
  create: (data: AgentCreate) => apiClient.post<Agent>("/agents", data),
  update: (id: string, data: AgentUpdate) => apiClient.put<Agent>(`/agents/${id}`, data),
  setDefault: (id: string) => apiClient.post<Agent>(`/agents/${id}/set-default`),
  delete: (id: string) => apiClient.delete(`/agents/${id}`),
}

export const agentVersionsApi = {
  list: (agentId: string) =>
    apiClient.get<AgentVersion[]>(`/agents/${agentId}/versions`),
  get: (agentId: string, versionNumber: number) =>
    apiClient.get<AgentVersion>(`/agents/${agentId}/versions/${versionNumber}`),
  restore: (agentId: string, versionNumber: number) =>
    apiClient.post<Agent>(`/agents/${agentId}/versions/${versionNumber}/restore`),
}

export const schedulesApi = {
  list: (agentId: string) =>
    apiClient.get<Schedule[]>(`/agents/${agentId}/schedules`),
  create: (agentId: string, data: ScheduleCreate) =>
    apiClient.post<Schedule>(`/agents/${agentId}/schedules`, data),
  update: (agentId: string, scheduleId: string, data: ScheduleUpdate) =>
    apiClient.patch<Schedule>(`/agents/${agentId}/schedules/${scheduleId}`, data),
  delete: (agentId: string, scheduleId: string) =>
    apiClient.delete(`/agents/${agentId}/schedules/${scheduleId}`),
}

export const publicTokensApi = {
  list: (agentId: string) =>
    apiClient.get<AgentPublicToken[]>(`/agents/${agentId}/public-tokens`),
  create: (agentId: string, data: CreatePublicTokenRequest) =>
    apiClient.post<AgentPublicTokenCreateResponse>(`/agents/${agentId}/public-tokens`, data),
  revoke: (agentId: string, tokenId: string) =>
    apiClient.delete(`/agents/${agentId}/public-tokens/${tokenId}`),
}
