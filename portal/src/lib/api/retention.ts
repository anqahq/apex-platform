import { apiClient } from "./client"

export interface RetentionPolicy {
  retain_conversations_days: number | null
  retain_audit_logs_days: number | null
  retain_eval_scores_days: number | null
  enabled: boolean
}

export interface RetentionUpdate {
  retain_conversations_days: number | null
  retain_audit_logs_days: number | null
  retain_eval_scores_days: number | null
  enabled: boolean
}

export const retentionApi = {
  getPolicy: () => apiClient.get<RetentionPolicy>("/orgs/retention"),
  setPolicy: (orgId: string, data: RetentionUpdate) =>
    apiClient.put<RetentionPolicy>(`/orgs/${orgId}/retention`, data),
}
