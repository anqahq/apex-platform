import { apiClient } from "./client"
import type {
  Webhook,
  WebhookCreate,
  WebhookCreateResponse,
  WebhookDelivery,
  WebhookTestResult,
  WebhookUpdate,
} from "@/lib/types/webhook"

export const webhooksApi = {
  list: () => apiClient.get<Webhook[]>("/webhooks"),
  create: (data: WebhookCreate) => apiClient.post<WebhookCreateResponse>("/webhooks", data),
  update: (id: string, data: WebhookUpdate) => apiClient.patch<Webhook>(`/webhooks/${id}`, data),
  delete: (id: string) => apiClient.delete(`/webhooks/${id}`),
  listDeliveries: (id: string) => apiClient.get<WebhookDelivery[]>(`/webhooks/${id}/deliveries`),
  test: (id: string) => apiClient.post<WebhookTestResult>(`/webhooks/${id}/test`),
}
