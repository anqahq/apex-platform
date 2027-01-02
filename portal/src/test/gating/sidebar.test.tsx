import { render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"
import { Sidebar } from "@/components/layout/Sidebar"
import { signInWith } from "@/test/auth"

vi.mock("next/navigation", () => ({ usePathname: () => "/home" }))
vi.mock("@/components/agents/AgentSelector", () => ({ AgentSelector: () => null }))
vi.mock("@/lib/hooks/useFeatures", () => ({ useFeatures: () => ({ isEnabled: () => true }) }))

const link = (name: string) => screen.queryByRole("link", { name })

describe("sidebar", () => {
  it("hides org-level links from a builder without org permissions", () => {
    signInWith(["agents:edit", "tools:create"])
    render(<Sidebar />)
    expect(link("Agents")).toBeInTheDocument()
    for (const name of ["Team", "Webhooks", "API Keys", "Audit Logs"]) expect(link(name)).not.toBeInTheDocument()
  })

  it("shows them to an admin", () => {
    signInWith(["org:manage", "org:members"], "org_admin")
    render(<Sidebar />)
    for (const name of ["Team", "Webhooks", "API Keys", "Audit Logs"]) expect(link(name)).toBeInTheDocument()
  })

  it("shows Evaluation to readers and builders, hides it from end users", () => {
    for (const permissions of [["evaluation:read"], ["agents:edit"], ["evaluation:view"]]) {
      signInWith(permissions)
      const { unmount } = render(<Sidebar />)
      expect(link("Evaluation")).toBeInTheDocument()
      unmount()
    }
    signInWith(["chat:send", "chat:view_own"], "end_user")
    render(<Sidebar />)
    expect(link("Evaluation")).not.toBeInTheDocument()
  })

  it("shows Tools only with tools:view", () => {
    signInWith(["evaluation:read", "connections:view"], "analyst")
    const { unmount } = render(<Sidebar />)
    expect(link("Tools")).not.toBeInTheDocument()
    unmount()
    signInWith(["tools:view"])
    render(<Sidebar />)
    expect(link("Tools")).toBeInTheDocument()
  })
})
