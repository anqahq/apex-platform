import { render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"
import WebhooksPage from "@/app/(dashboard)/settings/webhooks/page"
import { signInWith } from "@/test/auth"

vi.mock("@/components/settings/WebhooksCard", () => ({
  WebhooksCard: () => <div>webhooks-card</div>,
}))

describe("webhooks page", () => {
  it("shows a permission notice without org:manage", () => {
    signInWith(["agents:view", "agents:edit"])
    render(<WebhooksPage />)
    expect(screen.queryByText("webhooks-card")).not.toBeInTheDocument()
    expect(screen.getByRole("note")).toHaveTextContent("org:manage")
  })

  it("renders the manager with org:manage", () => {
    signInWith(["org:manage"], "org_admin")
    render(<WebhooksPage />)
    expect(screen.getByText("webhooks-card")).toBeInTheDocument()
  })
})
