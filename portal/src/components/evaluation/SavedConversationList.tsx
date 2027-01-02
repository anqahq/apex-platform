"use client"

import * as React from "react"
import { useQuery } from "@tanstack/react-query"
import { Card, CardContent } from "@/components/ui/card"
import { PermissionGate } from "@/components/auth/PermissionGate"
import { Button } from "@/components/ui/button"
import { Loader2, ChevronDown, MessageSquare, Plus } from "lucide-react"
import { evaluationApi } from "@/lib/api/evaluation"
import type { SavedConversation } from "@/lib/types/evaluation"
import { ConversationThread } from "./ConversationThread"

function formatDate(iso: string) {
  try {
    return new Date(iso).toLocaleString(undefined, { dateStyle: "short", timeStyle: "short" })
  } catch {
    return iso
  }
}

interface SavedConversationListProps {
  onCreateRun?: (savedConversationId: string) => void
}

function ConversationItem({
  item,
  onCreateRun,
}: {
  item: SavedConversation
  onCreateRun?: (id: string) => void
}) {
  const [expanded, setExpanded] = React.useState(false)

  const { data: detail, isLoading } = useQuery({
    queryKey: ["saved-conversation", item.id],
    queryFn: async () => {
      const res = await evaluationApi.getSavedConversation(item.id)
      return res.data
    },
    enabled: expanded,
    staleTime: 5 * 60 * 1000,
  })

  return (
    <div className="border rounded-lg overflow-hidden">
      <div className="flex items-center justify-between gap-3 p-4">
        <div className="flex-1 min-w-0">
          <p className="font-medium truncate">{item.label}</p>
          <p className="text-xs text-muted-foreground mt-0.5">
            {formatDate(item.created_at)}
            {item.message_count != null && (
              <span className="ml-2 bg-muted rounded px-1.5 py-0.5">
                {item.message_count} messages
              </span>
            )}
          </p>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {onCreateRun && (
            <PermissionGate permission="agents:edit">
              <Button variant="outline" size="sm" onClick={() => onCreateRun(item.id)}>
                <Plus className="h-3.5 w-3.5 mr-1" />
                Create run
              </Button>
            </PermissionGate>
          )}
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors"
          >
            <MessageSquare className="h-3.5 w-3.5" />
            <ChevronDown
              className={`h-3.5 w-3.5 transition-transform ${expanded ? "rotate-180" : ""}`}
            />
          </button>
        </div>
      </div>

      {expanded && (
        <div className="border-t bg-background p-4">
          {isLoading && <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />}
          {detail?.messages && <ConversationThread messages={detail.messages} />}
          {!isLoading && !detail?.messages && (
            <p className="text-sm text-muted-foreground">No messages.</p>
          )}
        </div>
      )}
    </div>
  )
}

export function SavedConversationList({ onCreateRun }: SavedConversationListProps) {
  const [skip, setSkip] = React.useState(0)
  const limit = 20

  const { data, isLoading, error } = useQuery({
    queryKey: ["saved-conversations", skip, limit],
    queryFn: async () => {
      const res = await evaluationApi.listSavedConversations({ skip, limit })
      return res.data
    },
    staleTime: 0,
    refetchOnWindowFocus: true,
  })

  const items = data?.items ?? []
  const total = data?.total ?? 0
  const hasMore = skip + items.length < total
  const hasPrev = skip > 0

  if (isLoading) {
    return (
      <div className="flex justify-center py-12">
        <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
      </div>
    )
  }

  if (error) {
    return <p className="text-destructive text-sm">Failed to load saved conversations.</p>
  }

  if (items.length === 0) {
    return (
      <Card>
        <CardContent className="pt-6">
          <div className="text-center py-12">
            <MessageSquare className="h-12 w-12 mx-auto text-muted-foreground mb-4" />
            <h3 className="text-lg font-semibold mb-2">No saved conversations</h3>
            <p className="text-muted-foreground">
              Save a conversation from the Test Agent page to see it here.
            </p>
          </div>
        </CardContent>
      </Card>
    )
  }

  return (
    <div className="space-y-4">
      <div className="space-y-3">
        {items.map((item: SavedConversation) => (
          <ConversationItem key={item.id} item={item} onCreateRun={onCreateRun} />
        ))}
      </div>

      {total > limit && (
        <div className="flex items-center justify-between">
          <p className="text-sm text-muted-foreground">
            Showing {skip + 1}–{skip + items.length} of {total}
          </p>
          <div className="flex gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={!hasPrev}
              onClick={() => setSkip((s) => Math.max(0, s - limit))}
            >
              Previous
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={!hasMore}
              onClick={() => setSkip((s) => s + limit)}
            >
              Next
            </Button>
          </div>
        </div>
      )}
    </div>
  )
}
