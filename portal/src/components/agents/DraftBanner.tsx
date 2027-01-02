"use client"

import Link from "next/link"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Loader2 } from "lucide-react"
import { agentDraftsApi, fetchAgentDraft } from "@/lib/api/improvements"
import { usePermissions } from "@/lib/hooks/usePermissions"
import { Button } from "@/components/ui/button"

export function DraftBanner({ agentId }: { agentId: string }) {
  const queryClient = useQueryClient()
  const { hasPermission } = usePermissions()
  const { data: draft } = useQuery({
    queryKey: ["agent-draft", agentId],
    queryFn: () => fetchAgentDraft(agentId),
  })

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["agent-draft", agentId] })
    void queryClient.invalidateQueries({ queryKey: ["agent", agentId] })
    void queryClient.invalidateQueries({ queryKey: ["agents"] })
  }
  const ship = useMutation({ mutationFn: () => agentDraftsApi.ship(agentId), onSuccess: refresh })
  const discard = useMutation({
    mutationFn: () => agentDraftsApi.discard(agentId),
    onSuccess: refresh,
  })

  if (!draft || !hasPermission("agents:edit")) return null
  const busy = ship.isPending || discard.isPending

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-amber-300 bg-amber-50 px-4 py-3 text-sm dark:border-amber-700 dark:bg-amber-900/20">
      <p>
        This agent has an unshipped <strong>draft</strong>. Chats still use the live version.
      </p>
      <div className="flex items-center gap-2">
        <Button asChild size="sm" variant="outline">
          <Link href="/evaluation">Test</Link>
        </Button>
        <Button size="sm" onClick={() => ship.mutate()} disabled={busy}>
          {ship.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : "Ship"}
        </Button>
        <Button size="sm" variant="outline" onClick={() => discard.mutate()} disabled={busy}>
          {discard.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : "Discard"}
        </Button>
      </div>
      {(ship.isError || discard.isError) && (
        <p className="w-full text-xs text-destructive">The action failed. Please try again.</p>
      )}
    </div>
  )
}
