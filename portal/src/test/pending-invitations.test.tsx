import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { PendingInvitations } from "@/components/auth/PendingInvitations"
import { signInWith } from "@/test/auth"

const api = vi.hoisted(() => ({
  listInvitations: vi.fn(),
  acceptInvitation: vi.fn().mockResolvedValue(undefined),
  declineInvitation: vi.fn().mockResolvedValue(undefined),
  getCurrentUser: vi.fn().mockResolvedValue({ organizations: [{ id: "o1", name: "Home", role: "org_admin" }] }),
}))
vi.mock("@/lib/api/auth", () => ({ authApi: api }))

const invitation = { org_id: "o2", org_name: "Acme Corp", role: "end_user", invited_at: "2027-01-02T00:00:00Z" }

const renderView = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <PendingInvitations />
    </QueryClientProvider>
  )

describe("pending invitations", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    signInWith([], "org_admin")
  })

  it("renders nothing without invitations", async () => {
    api.listInvitations.mockResolvedValue([])
    renderView()
    await waitFor(() => expect(api.listInvitations).toHaveBeenCalled())
    expect(screen.queryByRole("region", { name: /pending invitations/i })).not.toBeInTheDocument()
  })

  it("lists an invitation and accepts it only on click", async () => {
    api.listInvitations.mockResolvedValue([invitation])
    renderView()
    expect(await screen.findByText("Acme Corp")).toBeInTheDocument()
    expect(api.acceptInvitation).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole("button", { name: /accept/i }))
    await waitFor(() => expect(api.acceptInvitation).toHaveBeenCalledWith("o2"))
    await waitFor(() => expect(api.getCurrentUser).toHaveBeenCalled())
  })

  it("declines an invitation", async () => {
    api.listInvitations.mockResolvedValue([invitation])
    renderView()
    fireEvent.click(await screen.findByRole("button", { name: /decline/i }))
    await waitFor(() => expect(api.declineInvitation).toHaveBeenCalledWith("o2"))
    expect(api.acceptInvitation).not.toHaveBeenCalled()
  })

  it("shows the server's reason when accepting fails", async () => {
    api.listInvitations.mockResolvedValue([invitation])
    api.acceptInvitation.mockRejectedValueOnce({ response: { data: { detail: "This account cannot be added to another organization" } } })
    renderView()
    fireEvent.click(await screen.findByRole("button", { name: /accept/i }))
    expect(await screen.findByRole("alert")).toHaveTextContent("cannot be added")
  })
})
