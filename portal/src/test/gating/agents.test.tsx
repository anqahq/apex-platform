import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { render, screen } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import AgentsPage from "@/app/(dashboard)/agents/page"
import NewAgentPage from "@/app/(dashboard)/agents/new/page"
import { signInWith } from "@/test/auth"

vi.mock("@/lib/api/agents", () => ({
  agentsApi: {
    list: vi.fn().mockResolvedValue({
      data: [{ id: "a1", name: "Support bot", is_default: false, model_ref_id: "m1", tools: [] }],
    }),
    setDefault: vi.fn(),
  },
}))
vi.mock("@/components/packs/StartFromPack", () => ({ StartFromPack: () => null }))

// seeded built-in analyst (role_repository._BUILTIN_ROLES)
const ANALYST = ["evaluation:read", "monitoring:read", "conversations:read", "connections:view"]

const renderWithQuery = (ui: React.ReactElement) =>
  render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>)

describe("agents list", () => {
  beforeEach(() => vi.clearAllMocks())

  it.each(["end_user", "analyst"] as const)("hides write actions for %s", async (role) => {
    signInWith(role === "analyst" ? ANALYST : ["chat:send", "chat:view_own"], role)
    renderWithQuery(<AgentsPage />)
    expect(await screen.findByText("Support bot")).toBeInTheDocument()
    expect(screen.queryByText("Create Agent")).not.toBeInTheDocument()
    expect(screen.queryByText("Set default")).not.toBeInTheDocument()
  })

  it("shows write actions with agents:edit", async () => {
    signInWith(["agents:view", "agents:edit"])
    renderWithQuery(<AgentsPage />)
    expect(await screen.findByText("Set default")).toBeInTheDocument()
    expect(screen.getByText("Create Agent")).toBeInTheDocument()
  })
})

describe("new agent page reached by URL", () => {
  it("shows a permission notice instead of the form without agents:edit", () => {
    signInWith(ANALYST, "analyst")
    renderWithQuery(<NewAgentPage />)
    expect(screen.getByRole("note")).toHaveTextContent("agents:edit")
    expect(screen.queryByRole("button", { name: /create agent/i })).not.toBeInTheDocument()
  })
})
