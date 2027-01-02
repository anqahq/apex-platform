"use client"

import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { AlertTriangle, ChevronDown, ChevronUp, Loader2 } from "lucide-react"
import { evaluationApi } from "@/lib/api/evaluation"
import { agentsApi } from "@/lib/api/agents"
import { usePermissions } from "@/lib/hooks/usePermissions"
import { ImprovementPanel } from "@/components/evaluation/ImprovementPanel"
import type { WeakSpotCluster, WeakSpotItem } from "@/lib/types/evaluation"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Button } from "@/components/ui/button"

const DAY_OPTIONS = [7, 14, 30, 90] as const
const THRESHOLD_OPTIONS = [2.0, 2.5, 3.0, 3.5] as const

function ScoreBadge({ score }: { score: number }) {
  const color =
    score < 2 ? "bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400"
    : score < 3 ? "bg-orange-100 text-orange-800 dark:bg-orange-900/30 dark:text-orange-400"
    : "bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400"
  return (
    <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${color}`}>
      {score.toFixed(1)}
    </span>
  )
}

function ConversationItem({ item }: { item: WeakSpotItem }) {
  const [expanded, setExpanded] = useState(false)
  const preview = expanded ? item.preview_text : item.preview_text.slice(0, 180)
  const truncated = item.preview_text.length > 180

  return (
    <div className="rounded-md border bg-muted/40 px-3 py-2 text-sm space-y-1">
      <div className="flex items-center justify-between gap-2">
        <span className="font-medium truncate">{item.label}</span>
        <ScoreBadge score={item.avg_score} />
      </div>
      <p className="text-muted-foreground text-xs leading-relaxed">
        {preview}
        {truncated && !expanded && "…"}
      </p>
      {truncated && (
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="text-xs text-primary hover:underline"
        >
          {expanded ? "Show less" : "Show more"}
        </button>
      )}
    </div>
  )
}

function ClusterCard({
  cluster,
  index,
  agentId,
}: {
  cluster: WeakSpotCluster
  index: number
  agentId: string
}) {
  const { hasPermission } = usePermissions()
  const [open, setOpen] = useState(index === 0)

  return (
    <Card>
      <CardHeader
        className="cursor-pointer select-none"
        onClick={() => setOpen((v) => !v)}
      >
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <span className="shrink-0 flex h-7 w-7 items-center justify-center rounded-full bg-destructive/10 text-destructive text-xs font-bold">
              {cluster.size}
            </span>
            <CardTitle className="text-sm font-medium leading-snug line-clamp-2">
              {cluster.theme}
            </CardTitle>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <ScoreBadge score={cluster.avg_score} />
            {open ? (
              <ChevronUp className="h-4 w-4 text-muted-foreground" />
            ) : (
              <ChevronDown className="h-4 w-4 text-muted-foreground" />
            )}
          </div>
        </div>
      </CardHeader>

      {open && (
        <CardContent className="space-y-2 pt-0">
          {cluster.items.map((item) => (
            <ConversationItem key={item.score_id} item={item} />
          ))}
          {cluster.size > cluster.items.length && (
            <p className="text-xs text-muted-foreground text-center pt-1">
              +{cluster.size - cluster.items.length} more in this cluster
            </p>
          )}
          {agentId && hasPermission("agents:edit") && (
            <ImprovementPanel agentId={agentId} cluster={cluster} />
          )}
        </CardContent>
      )}
    </Card>
  )
}

export function WeakSpotsView() {
  const [days, setDays] = useState<number>(30)
  const [threshold, setThreshold] = useState<number>(3.0)
  const [agentId, setAgentId] = useState<string>("")

  const { data: agents = [] } = useQuery({
    queryKey: ["agents"],
    queryFn: () => agentsApi.list().then((r) => r.data),
  })

  const { data, isLoading, error, refetch, isFetching } = useQuery({
    queryKey: ["weak-spots", days, threshold, agentId],
    queryFn: () =>
      evaluationApi.getWeakSpots({ days, threshold, agent_id: agentId || undefined }).then((r) => r.data),
    staleTime: 60_000,
  })

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="space-y-1">
          <p className="text-sm font-medium">Window</p>
          <div className="flex gap-1">
            {DAY_OPTIONS.map((d) => (
              <Button
                key={d}
                variant={days === d ? "default" : "outline"}
                size="sm"
                onClick={() => setDays(d)}
              >
                {d}d
              </Button>
            ))}
          </div>
        </div>
        <div className="space-y-1">
          <p className="text-sm font-medium">Score threshold (≤)</p>
          <div className="flex gap-1">
            {THRESHOLD_OPTIONS.map((t) => (
              <Button
                key={t}
                variant={threshold === t ? "default" : "outline"}
                size="sm"
                onClick={() => setThreshold(t)}
              >
                {t.toFixed(1)}
              </Button>
            ))}
          </div>
        </div>
        <div className="space-y-1">
          <p className="text-sm font-medium">Agent</p>
          <select
            value={agentId}
            onChange={(e) => setAgentId(e.target.value)}
            className="h-9 rounded-md border bg-background px-2 text-sm"
            aria-label="Agent"
          >
            <option value="">All agents</option>
            {agents.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
          </select>
        </div>
        <Button variant="outline" size="sm" onClick={() => void refetch()} disabled={isFetching}>
          {isFetching ? <Loader2 className="h-4 w-4 animate-spin" /> : "Refresh"}
        </Button>
      </div>

      {isLoading && (
        <div className="flex justify-center py-16">
          <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
        </div>
      )}

      {error && (
        <Card>
          <CardContent className="pt-6 text-center text-destructive text-sm">
            Failed to load weak spots. Please try again.
          </CardContent>
        </Card>
      )}

      {!isLoading && !error && data && (
        <>
          {data.total_weak_scores === 0 ? (
            <Card>
              <CardContent className="pt-6">
                <div className="flex flex-col items-center justify-center py-12 text-center space-y-3">
                  <AlertTriangle className="h-10 w-10 text-muted-foreground" />
                  <h3 className="text-lg font-semibold">No weak spots found</h3>
                  <p className="text-muted-foreground text-sm max-w-sm">
                    No completed evaluation scores below {threshold.toFixed(1)} in the last {days} days.
                    Run more evaluations or raise the threshold.
                  </p>
                </div>
              </CardContent>
            </Card>
          ) : (
            <>
              <div className="flex items-center gap-3 text-sm text-muted-foreground">
                <span>
                  <strong className="text-foreground">{data.total_weak_scores}</strong> low-scoring
                  conversations (≤{data.threshold.toFixed(1)}) grouped into{" "}
                  <strong className="text-foreground">{data.clusters.length}</strong>{" "}
                  {data.clusters.length === 1 ? "cluster" : "clusters"}
                </span>
                {data.note && (
                  <span className="italic">— {data.note}</span>
                )}
              </div>
              {!agentId && (
                <p className="text-xs text-muted-foreground">
                  Pick an agent to get a suggested fix for a weak spot.
                </p>
              )}
              <div className="space-y-3">
                {data.clusters.map((cluster, i) => (
                  <ClusterCard key={cluster.cluster_id} cluster={cluster} index={i} agentId={agentId} />
                ))}
              </div>
            </>
          )}
        </>
      )}
    </div>
  )
}
