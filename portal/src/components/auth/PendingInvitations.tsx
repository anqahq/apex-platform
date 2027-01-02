"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { useState } from "react"
import { authApi } from "@/lib/api/auth"
import { useAuthStore } from "@/lib/store/authStore"

const QUERY_KEY = ["auth", "invitations"]

function errorMessage(error: unknown): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  return typeof detail === "string" ? detail : "Could not update the invitation. Try again."
}

/** Invitations to other organizations wait here until the signed-in user accepts or declines. */
export function PendingInvitations() {
  const queryClient = useQueryClient()
  const signedIn = useAuthStore((s) => s.isAuthenticated)
  const updateUser = useAuthStore((s) => s.updateUser)
  const [notice, setNotice] = useState("")

  const { data: invitations = [] } = useQuery({
    queryKey: QUERY_KEY,
    queryFn: authApi.listInvitations,
    enabled: signedIn,
  })

  const accept = useMutation({
    mutationFn: (orgId: string) => authApi.acceptInvitation(orgId),
    onSuccess: async () => {
      try {
        const refreshed = await authApi.getCurrentUser()
        updateUser({ organizations: refreshed.organizations })
      } catch {
        setNotice("Invitation accepted. Sign in again to see the new organization.")
      }
      await queryClient.invalidateQueries({ queryKey: QUERY_KEY })
    },
  })
  const decline = useMutation({
    mutationFn: (orgId: string) => authApi.declineInvitation(orgId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: QUERY_KEY }),
  })

  if (invitations.length === 0 && !notice) return null
  const failure = accept.error ?? decline.error
  const busy = accept.isPending || decline.isPending

  return (
    <section aria-label="Pending invitations" className="space-y-2">
      <h2 className="text-sm font-semibold">Pending invitations</h2>
      {invitations.map((invitation) => (
        <Card key={invitation.org_id}>
          <CardContent className="flex items-center justify-between gap-4 p-4">
            <p className="text-sm">
              You were invited to join <strong>{invitation.org_name}</strong>. You are not a member until
              you accept.
            </p>
            <div className="flex shrink-0 gap-2">
              <Button size="sm" disabled={busy} onClick={() => accept.mutate(invitation.org_id)}>
                Accept
              </Button>
              <Button size="sm" variant="outline" disabled={busy} onClick={() => decline.mutate(invitation.org_id)}>
                Decline
              </Button>
            </div>
          </CardContent>
        </Card>
      ))}
      {notice ? <p role="status" className="text-sm text-muted-foreground">{notice}</p> : null}
      {failure ? (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(failure)}
        </p>
      ) : null}
    </section>
  )
}
