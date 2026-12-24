import { apiClient } from "./client"

export const monitoringApi = {
  getSummary: (days = 7) =>
    apiClient.get("/monitoring/summary", { params: { days } }),
  getDailyUsage: (days = 7) =>
    apiClient.get("/monitoring/usage", { params: { days } }),
  getToolStats: (days = 7) =>
    apiClient.get("/monitoring/tools", { params: { days } }),
  getAgentBreakdown: (days = 7) =>
    apiClient.get("/monitoring/agents", { params: { days } }),
}
