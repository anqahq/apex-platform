import { apiClient } from "./client"
import type {
  Connection,
  ConnectionCreate,
  ConnectionTestRequest,
  ConnectionTestResult,
  ProviderModel,
} from "@/lib/types/model"

export const connectionsApi = {
  list: () => apiClient.get<Connection[]>("/connections"),
  create: (data: ConnectionCreate) => apiClient.post<Connection>("/connections", data),
  get: (id: string) => apiClient.get<Connection>(`/connections/${id}`),
  update: (id: string, data: Partial<ConnectionCreate>) => apiClient.put<Connection>(`/connections/${id}`, data),
  delete: (id: string, force = false) =>
    apiClient.delete(`/connections/${id}`, force ? { params: { force: true } } : undefined),
  testDraft: (data: ConnectionTestRequest) =>
    apiClient.post<ConnectionTestResult>("/connections/test", data),
  testSaved: (id: string) => apiClient.post<ConnectionTestResult>(`/connections/${id}/test`),
  models: (id: string) => apiClient.get<ProviderModel[]>(`/connections/${id}/models`),
}

/** Plain-language message from an API error (FastAPI `detail`). */
export function apiErrorMessage(e: unknown, fallback = "Something went wrong"): string {
  const err = e as { response?: { data?: { detail?: unknown } }; message?: string }
  const detail = err?.response?.data?.detail
  if (typeof detail === "string" && detail) return detail
  if (Array.isArray(detail)) {
    const msgs = detail.map((d) => (d && typeof d === "object" && "msg" in d ? String((d as { msg: unknown }).msg) : "")).filter(Boolean)
    if (msgs.length) return msgs.join("; ")
  }
  return err?.message || fallback
}
