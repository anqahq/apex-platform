import { mapAuthUserFromApi, type ApiUserPayload } from "../auth/mapApiUser"
import { apiClient } from "./client"
import type { User } from "../store/authStore"

export interface RegisterData {
  email: string
  password: string
  name?: string
  organization_name?: string
}

export interface LoginData {
  email: string
  password: string
}

export interface AuthResponse {
  access_token: string
  token_type: string
  user: User
}

function mapAuthResponse(raw: { access_token: string; token_type?: string; user: ApiUserPayload }): AuthResponse {
  return {
    access_token: raw.access_token,
    token_type: raw.token_type ?? "bearer",
    user: mapAuthUserFromApi(raw.user),
  }
}

export interface SwitchOrgData {
  org_id: string
}

export interface InviteData {
  email: string
  name?: string
}

export type InviteResponse =
  | { invite_token: string; email: string }
  | { message: string; email: string }

export interface AcceptInviteData {
  token: string
  password: string
}

export interface PendingInvitation {
  org_id: string
  org_name: string
  role: string
  invited_at: string
}

export const authApi = {
  /**
   * Register a new user
   */
  register: async (data: RegisterData): Promise<AuthResponse> => {
    const response = await apiClient.post("/auth/register", data)
    return mapAuthResponse(response.data)
  },

  /**
   * Login user
   */
  login: async (data: LoginData): Promise<AuthResponse> => {
    const response = await apiClient.post("/auth/login", data)
    return mapAuthResponse(response.data)
  },

  /**
   * Get current user information
   */
  getCurrentUser: async (): Promise<User> => {
    const response = await apiClient.get("/auth/me")
    return mapAuthUserFromApi(response.data)
  },

  /**
   * Switch active organization
   */
  switchOrganization: async (orgId: string): Promise<AuthResponse> => {
    const response = await apiClient.post("/auth/switch-org", {
      org_id: orgId,
    })
    return mapAuthResponse(response.data)
  },

  /**
   * Refresh token (if implemented)
   */
  refreshToken: async (): Promise<{ access_token: string }> => {
    const response = await apiClient.post<{ access_token: string }>("/auth/refresh")
    return response.data
  },

  /**
   * Logout: clear conversation state on the backend (Redis) for the current user.
   * Call before clearing local token so the backend can identify the user.
   */
  logout: async (): Promise<void> => {
    await apiClient.post("/auth/logout")
  },

  invite: async (data: InviteData): Promise<InviteResponse> => {
    const response = await apiClient.post<InviteResponse>("/auth/invite", data)
    return response.data
  },

  acceptInvite: async (data: AcceptInviteData): Promise<AuthResponse> => {
    const response = await apiClient.post("/auth/accept-invite", data)
    return mapAuthResponse(response.data)
  },

  listInvitations: async (): Promise<PendingInvitation[]> => {
    const response = await apiClient.get<PendingInvitation[]>("/auth/invitations")
    return response.data
  },

  acceptInvitation: async (orgId: string): Promise<void> => {
    await apiClient.post(`/auth/invitations/${encodeURIComponent(orgId)}/accept`)
  },

  declineInvitation: async (orgId: string): Promise<void> => {
    await apiClient.post(`/auth/invitations/${encodeURIComponent(orgId)}/decline`)
  },
}
