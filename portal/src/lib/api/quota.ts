import { apiClient } from "./client"

export interface OrgQuota {
  period: string
  reset_at: string
  tokens_used: number
  requests_used: number
  monthly_token_limit: number | null
  monthly_request_limit: number | null
  alert_threshold_pct: number
}

export interface QuotaUpdate {
  monthly_token_limit: number | null
  monthly_request_limit: number | null
  alert_threshold_pct: number
}

export const quotaApi = {
  getUsage: () => apiClient.get<OrgQuota>("/orgs/quota"),
  setLimits: (orgId: string, data: QuotaUpdate) =>
    apiClient.put<OrgQuota>(`/orgs/${orgId}/quota`, data),
}
