import { apiClient } from "./client"

export interface AuditLogEntry {
  id: string
  organization_id: string
  user_id: string | null
  user_email: string
  action: string
  resource_type: string
  resource_id: string | null
  ip_address: string | null
  user_agent: string | null
  payload: Record<string, unknown> | null
  created_at: string
}

export interface AuditLogPage {
  items: AuditLogEntry[]
  total: number
  limit: number
  offset: number
}

export interface AuditLogFilters {
  user_id?: string
  action?: string
  resource_type?: string
  start?: string
  end?: string
  limit?: number
  offset?: number
}

export const auditLogsApi = {
  list: (filters: AuditLogFilters = {}) => {
    const params = new URLSearchParams()
    if (filters.user_id) params.set("user_id", filters.user_id)
    if (filters.action) params.set("action", filters.action)
    if (filters.resource_type) params.set("resource_type", filters.resource_type)
    if (filters.start) params.set("start", filters.start)
    if (filters.end) params.set("end", filters.end)
    if (filters.limit != null) params.set("limit", String(filters.limit))
    if (filters.offset != null) params.set("offset", String(filters.offset))
    const qs = params.toString()
    return apiClient.get<AuditLogPage>(`/audit-logs${qs ? `?${qs}` : ""}`)
  },

  listActions: () => apiClient.get<{ actions: string[] }>("/audit-logs/actions"),

  exportCsv: (filters: AuditLogFilters = {}): string => {
    const params = new URLSearchParams()
    if (filters.user_id) params.set("user_id", filters.user_id)
    if (filters.action) params.set("action", filters.action)
    if (filters.resource_type) params.set("resource_type", filters.resource_type)
    if (filters.start) params.set("start", filters.start)
    if (filters.end) params.set("end", filters.end)
    params.set("limit", "500")
    return `/api/v1/audit-logs?${params.toString()}`
  },
}
