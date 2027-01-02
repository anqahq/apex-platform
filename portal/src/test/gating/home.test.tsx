import { render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"
import HomePage from "@/app/(dashboard)/home/page"
import { signInWith } from "@/test/auth"

vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: vi.fn() }) }))
vi.mock("@/lib/setup/useSetupFacts", () => ({
  useSetupFacts: () => ({
    facts: { modelCount: 1, agentCount: 1, chatted: true, suiteCount: 0 },
    isLoading: false,
  }),
}))

describe("home checklist", () => {
  it("leaves out the test suite step without evaluation read", () => {
    signInWith(["chat:send", "chat:view_own"], "end_user")
    render(<HomePage />)
    expect(screen.getByText("Have a first chat")).toBeInTheDocument()
    expect(screen.queryByText("Create a first test suite")).not.toBeInTheDocument()
  })

  it("shows it with evaluation read", () => {
    signInWith(["evaluation:read"], "analyst")
    render(<HomePage />)
    expect(screen.getByText("Create a first test suite")).toBeInTheDocument()
  })
})
