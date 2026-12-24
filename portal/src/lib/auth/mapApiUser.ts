import type { Organization, User, UserRole } from "@/lib/store/authStore"

type ApiOrg = { id: string; name: string; role: string }

export type ApiUserPayload = {
  id: string
  email: string
  name?: string | null
  is_super_admin?: boolean
  isSuperAdmin?: boolean
  current_org_id?: string
  currentOrgId?: string
  current_org_name?: string | null
  currentOrgName?: string | null
  current_role?: string
  currentRole?: string
  permissions?: string[]
  organizations?: ApiOrg[]
}

export function mapAuthUserFromApi(raw: ApiUserPayload): User {
  const organizations: Organization[] = (raw.organizations ?? []).map((o) => ({
    id: o.id,
    name: o.name,
    role: o.role as UserRole,
  }))

  return {
    id: raw.id,
    email: raw.email,
    name: raw.name ?? undefined,
    isSuperAdmin: Boolean(raw.isSuperAdmin ?? raw.is_super_admin),
    currentOrgId: String(raw.currentOrgId ?? raw.current_org_id ?? ""),
    currentOrgName: raw.currentOrgName ?? raw.current_org_name ?? undefined,
    currentRole: (raw.currentRole ?? raw.current_role) as UserRole,
    permissions: raw.permissions ?? [],
    organizations,
  }
}
