import { apiClient } from "./client"

export type FeatureName =
  | "schedules"
  | "webhooks"
  | "sso"
  | "custom_roles"
  | "retention"

export interface FeaturesResponse {
  features: string[]
  signup_open: boolean
}

export const metaApi = {
  getFeatures: async (): Promise<FeaturesResponse> =>
    (await apiClient.get<FeaturesResponse>("/meta/features")).data,
}
