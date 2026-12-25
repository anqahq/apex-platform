import { apiClient } from "./client"

export interface Role {
  id: string
  organization_id: string
  name: string
  permissions: string[]
  is_system: boolean
  created_at: string
}

export interface CreateRoleData {
  name: string
  permissions: string[]
}

export interface UpdateRoleData {
  name?: string
  permissions?: string[]
}

export const rolesApi = {
  list: async (): Promise<Role[]> => {
    const res = await apiClient.get<Role[]>("/roles")
    return res.data
  },

  create: async (data: CreateRoleData): Promise<Role> => {
    const res = await apiClient.post<Role>("/roles", data)
    return res.data
  },

  update: async (id: string, data: UpdateRoleData): Promise<Role> => {
    const res = await apiClient.patch<Role>(`/roles/${id}`, data)
    return res.data
  },

  delete: async (id: string): Promise<void> => {
    await apiClient.delete(`/roles/${id}`)
  },

  listMemberRoles: async (userId: string): Promise<Role[]> => {
    const res = await apiClient.get<Role[]>(`/roles/members/${userId}/roles`)
    return res.data
  },

  assignRole: async (userId: string, roleId: string): Promise<void> => {
    await apiClient.post(`/roles/members/${userId}/roles`, { role_id: roleId })
  },

  unassignRole: async (userId: string, roleId: string): Promise<void> => {
    await apiClient.delete(`/roles/members/${userId}/roles/${roleId}`)
  },
}

export const ALL_PERMISSIONS = [
  "agents:create", "agents:edit", "agents:view", "agents:delete", "agents:*",
  "knowledge:create", "knowledge:edit", "knowledge:view", "knowledge:delete", "knowledge:*",
  "tools:create", "tools:edit", "tools:view", "tools:delete", "tools:*",
  "evaluation:create", "evaluation:edit", "evaluation:view", "evaluation:delete",
  "monitoring:view",
  "connections:view", "connections:manage",
  "conversations:read",
  "chat:send", "chat:view_own", "chat:*",
  "org:manage", "org:billing", "org:members",
  "*",
] as const
