import { renderHook } from "@testing-library/react"
import { beforeEach, describe, expect, it } from "vitest"
import { usePermissions } from "@/lib/hooks/usePermissions"
import { useAuthStore } from "@/lib/store/authStore"
import { signInWith } from "@/test/auth"

const has = (permission: string) => renderHook(() => usePermissions()).result.current.hasPermission(permission)

describe("usePermissions.hasPermission (mirrors apex core.security.has_permission)", () => {
  beforeEach(() => useAuthStore.setState({ user: null, token: null, isAuthenticated: false }))

  it("denies everything when signed out", () => {
    expect(has("agents:edit")).toBe(false)
  })

  it("matches expanded JWT permissions literally", () => {
    signInWith(["agents:create", "agents:edit", "agents:view", "agents:delete"])
    expect(has("agents:edit")).toBe(true)
    expect(has("org:manage")).toBe(false)
  })

  it("grants everything to *", () => {
    signInWith(["*"], "super_admin")
    expect(has("org:manage")).toBe(true)
  })

  it("does not treat a resource wildcard as a blanket grant", () => {
    signInWith(["org:*"])
    expect(has("org:manage")).toBe(false)
  })
})
