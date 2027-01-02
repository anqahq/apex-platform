import { useAuthStore, type User, type UserRole } from "@/lib/store/authStore"

export function signInWith(permissions: string[], role: UserRole = "agent_builder") {
  const user: User = {
    id: "u1",
    email: "u@example.test",
    isSuperAdmin: false,
    currentOrgId: "o1",
    currentRole: role,
    permissions,
    organizations: [],
  }
  useAuthStore.setState({ user, token: "t", isAuthenticated: true, isLoading: false })
}
