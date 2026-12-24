import { apiClient } from "./client"
import type { ApiKey, ApiKeyCreate, ApiKeyCreateResponse } from "@/lib/types/api-key"

export const apiKeysApi = {
  list: () => apiClient.get<ApiKey[]>("/api-keys"),
  create: (data: ApiKeyCreate) => apiClient.post<ApiKeyCreateResponse>("/api-keys", data),
  revoke: (id: string) => apiClient.delete(`/api-keys/${id}`),
}
