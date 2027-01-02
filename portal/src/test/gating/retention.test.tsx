import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"
import RetentionPage from "@/app/(dashboard)/settings/retention/page"
import { signInWith } from "@/test/auth"

vi.mock("@/lib/api/retention", () => ({
  retentionApi: {
    getPolicy: vi.fn().mockResolvedValue({
      data: { retain_conversations_days: 30, retain_audit_logs_days: null, retain_eval_scores_days: null, enabled: false },
    }),
    setPolicy: vi.fn(),
  },
}))

const renderPage = () =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <RetentionPage />
    </QueryClientProvider>
  )

describe("retention page", () => {
  it("is read-only without org:manage", async () => {
    signInWith(["agents:edit"])
    renderPage()
    expect(await screen.findByDisplayValue("30")).toBeDisabled()
    expect(screen.queryByRole("button", { name: /save policy/i })).not.toBeInTheDocument()
    expect(screen.getByRole("note")).toHaveTextContent("org:manage")
  })

  it("is editable with org:manage", async () => {
    signInWith(["org:manage"], "org_admin")
    renderPage()
    expect(await screen.findByDisplayValue("30")).toBeEnabled()
    expect(screen.getByRole("button", { name: /save policy/i })).toBeInTheDocument()
  })
})
