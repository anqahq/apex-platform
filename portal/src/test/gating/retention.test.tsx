import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { render, screen } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import RetentionPage from "@/app/(dashboard)/settings/retention/page"
import { retentionApi } from "@/lib/api/retention"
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
  beforeEach(() => vi.clearAllMocks())

  it("shows only the permission notice, without reading the policy, without org:manage", () => {
    signInWith(["agents:edit"])
    renderPage()
    expect(screen.getByRole("note")).toHaveTextContent("org:manage")
    expect(screen.queryByDisplayValue("30")).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /save policy/i })).not.toBeInTheDocument()
    expect(retentionApi.getPolicy).not.toHaveBeenCalled()
  })

  it("is editable with org:manage", async () => {
    signInWith(["org:manage"], "org_admin")
    renderPage()
    expect(await screen.findByDisplayValue("30")).toBeEnabled()
    expect(screen.getByRole("button", { name: /save policy/i })).toBeInTheDocument()
  })
})
