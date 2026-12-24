import type { UserRole } from "@/lib/store/authStore"

export function isEndUserRole(role: UserRole | null | undefined): boolean {
  return role === "end_user"
}

export const CONSUMER_ENTRY_PATH = "/chat"
export const DASHBOARD_ENTRY_PATH = "/dashboard"

export function postAuthPathForRole(role: UserRole | null | undefined): string {
  return isEndUserRole(role) ? CONSUMER_ENTRY_PATH : DASHBOARD_ENTRY_PATH
}
