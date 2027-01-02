import { apiClient } from "./client"
import type { Agent } from "@/lib/types/agent"
import type { TestSuite } from "@/lib/types/evaluation"
import type { CheckReport } from "@/lib/types/check"

export const checksApi = {
  get: (checkId: string) => apiClient.get<CheckReport>(`/evaluation/checks/${checkId}`),
  getSuite: (suiteId: string) => apiClient.get<TestSuite>(`/evaluation/test-suites/${suiteId}`),
  shipDraft: (agentId: string, note: string) =>
    apiClient.post<Agent>(`/agents/${agentId}/draft/ship`, { note }),
}
