import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"
import WebhooksPage from "@/app/(dashboard)/settings/webhooks/page"
import { signInWith } from "@/test/auth"

vi.mock("@/lib/api/webhooks", () => ({
  webhooksApi: {
    list: vi.fn().mockResolvedValue({
      data: [
        { id: "w1", name: "Deploy hook", url: "https://example.test/h", events: ["agent.updated"], enabled: true, created_at: "2027-01-01T00:00:00Z" },
      ],
    }),
  },
}))

const renderPage = () =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <WebhooksPage />
    </QueryClientProvider>
  )

describe("webhooks page", () => {
  it("shows a read-only list without org:manage", async () => {
    signInWith(["evaluation:read", "monitoring:read", "conversations:read", "connections:view"], "analyst")
    renderPage()
    expect(await screen.findByText("Deploy hook")).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /add webhook/i })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /test/i })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /disable/i })).not.toBeInTheDocument()
    expect(screen.getByRole("note")).toHaveTextContent("org:manage")
  })

  it("shows write controls with org:manage", async () => {
    signInWith(["org:manage"], "org_admin")
    renderPage()
    expect(await screen.findByText("Deploy hook")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: /add webhook/i })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: /test/i })).toBeInTheDocument()
  })
})
