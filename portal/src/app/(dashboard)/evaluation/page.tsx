"use client"

import Link from "next/link"
import { useQuery } from "@tanstack/react-query"
import { PermissionGate } from "@/components/auth/PermissionGate"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Label } from "@/components/ui/label"
import { ClipboardList, Loader2, ChevronRight, Plus, RefreshCw } from "lucide-react"
import { evaluationApi } from "@/lib/api/evaluation"
import type { RunListItem } from "@/lib/types/evaluation"
import { JudgeConfigSection } from "@/components/evaluation/JudgeConfigSection"
import { CreateRunForm } from "@/components/evaluation/CreateRunForm"
import { SavedConversationList } from "@/components/evaluation/SavedConversationList"
import { ScoreTrendsChart } from "@/components/evaluation/ScoreTrendsChart"
import { TestSuiteSection } from "@/components/evaluation/TestSuiteSection"
import { WeakSpotsView } from "@/components/evaluation/WeakSpotsView"
import { useState } from "react"

const STATUS_OPTIONS = [
  { value: "", label: "All statuses" },
  { value: "pending", label: "Pending" },
  { value: "running", label: "Running" },
  { value: "completed", label: "Completed" },
  { value: "failed", label: "Failed" },
]

function formatDate(iso: string) {
  try {
    return new Date(iso).toLocaleString(undefined, {
      dateStyle: "short",
      timeStyle: "short",
    })
  } catch {
    return iso
  }
}

function StatusBadge({ status }: { status: string }) {
  const variant =
    status === "completed"
      ? "bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400"
      : status === "failed"
        ? "bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400"
        : status === "running"
          ? "bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-400"
          : "bg-muted text-muted-foreground"
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${variant}`}
    >
      {status}
    </span>
  )
}

export default function EvaluationPage() {
  const [tab, setTab] = useState<"runs" | "conversations" | "trends" | "suites" | "weak-spots">("runs")
  const [trendDays, setTrendDays] = useState(30)
  const [statusFilter, setStatusFilter] = useState("")
  const [skip, setSkip] = useState(0)
  const [createRunOpen, setCreateRunOpen] = useState(false)
  const [preselectedConvId, setPreselectedConvId] = useState<string | null>(null)
  const limit = 20

  const { data, isLoading, error, refetch, isFetching } = useQuery({
    queryKey: ["evaluation-runs", statusFilter, skip, limit],
    queryFn: async () => {
      const res = await evaluationApi.listRuns({
        status: statusFilter || undefined,
        skip,
        limit,
      })
      return res.data
    },
    staleTime: 0,
    refetchOnWindowFocus: true,
  })

  const { data: trendsData, isLoading: trendsLoading } = useQuery({
    queryKey: ["evaluation-trends", trendDays],
    queryFn: async () => {
      const res = await evaluationApi.getTrends(trendDays)
      return res.data
    },
    enabled: tab === "trends",
    staleTime: 60_000,
  })

  const runs = data?.items ?? []
  const total = data?.total ?? 0
  const hasMore = skip + runs.length < total
  const hasPrev = skip > 0

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold">Evaluation</h1>
          <p className="text-muted-foreground">
            View evaluation runs and scores
          </p>
        </div>
        <div className="flex gap-2">
          {tab === "runs" && (
            <>
              <Button
                variant="outline"
                onClick={() => void refetch()}
                disabled={isFetching}
              >
                <RefreshCw
                  className={`mr-2 h-4 w-4 ${isFetching ? "animate-spin" : ""}`}
                />
                Refresh
              </Button>
              <PermissionGate permission="agents:edit">
                <Button onClick={() => setCreateRunOpen(true)}>
                  <Plus className="mr-2 h-4 w-4" />
                  Create run
                </Button>
              </PermissionGate>
            </>
          )}
        </div>
      </div>

      <div className="flex gap-0 border-b">
        {(["runs", "conversations", "trends", "suites", "weak-spots"] as const).map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => setTab(t)}
            className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px transition-colors ${
              tab === t
                ? "border-primary text-foreground"
                : "border-transparent text-muted-foreground hover:text-foreground"
            }`}
          >
            {t === "runs" ? "Runs"
              : t === "conversations" ? "Saved Conversations"
              : t === "trends" ? "Trends"
              : t === "suites" ? "Suites"
              : "Weak Spots"}
          </button>
        ))}
      </div>

      {tab === "runs" && (
        <>
          <JudgeConfigSection />

          <div className="flex flex-wrap items-end gap-4">
            <div className="space-y-2">
              <Label htmlFor="status">Status</Label>
              <select
                id="status"
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value)
                  setSkip(0)
                }}
                className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
              >
                {STATUS_OPTIONS.map((opt) => (
                  <option key={opt.value || "all"} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {isLoading && (
            <div className="flex justify-center py-12">
              <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
            </div>
          )}

          {error && (
            <Card>
              <CardContent className="pt-6">
                <p className="text-destructive">
                  Failed to load evaluation runs. Please try again.
                </p>
              </CardContent>
            </Card>
          )}

          {!isLoading && !error && runs.length === 0 && (
            <Card>
              <CardContent className="pt-6">
                <div className="flex flex-col items-center justify-center py-12 text-center">
                  <ClipboardList className="h-12 w-12 text-muted-foreground mb-4" />
                  <h3 className="text-lg font-semibold mb-2">No evaluation runs yet</h3>
                  <p className="text-muted-foreground max-w-sm mb-4">
                    Create a run from a saved conversation and a judge config.
                  </p>
                  <PermissionGate permission="agents:edit">
                    <Button onClick={() => setCreateRunOpen(true)}>
                      <Plus className="mr-2 h-4 w-4" />
                      Create run
                    </Button>
                  </PermissionGate>
                </div>
              </CardContent>
            </Card>
          )}

          {!isLoading && !error && runs.length > 0 && (
            <>
              <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
                {runs.map((run: RunListItem) => (
                  <Link key={run.id} href={`/evaluation/${run.id}`}>
                    <Card className="h-full cursor-pointer transition-shadow hover:shadow-md">
                      <CardHeader className="flex flex-row items-start justify-between space-y-0 pb-2">
                        <div className="space-y-1">
                          <CardTitle className="text-base font-medium truncate max-w-[180px]">
                            {run.name ?? run.id.slice(0, 8) + "…"}
                          </CardTitle>
                          <CardDescription>
                            {run.scope_type} • {run.score_count} score{run.score_count !== 1 ? "s" : ""}
                          </CardDescription>
                        </div>
                        <ChevronRight className="h-4 w-4 text-muted-foreground shrink-0" />
                      </CardHeader>
                      <CardContent>
                        <div className="flex items-center justify-between text-sm">
                          <StatusBadge status={run.status} />
                          <span className="text-muted-foreground">
                            {formatDate(run.created_at)}
                          </span>
                        </div>
                        {run.error_message && (
                          <p className="mt-2 text-xs text-destructive truncate" title={run.error_message}>
                            {run.error_message}
                          </p>
                        )}
                      </CardContent>
                    </Card>
                  </Link>
                ))}
              </div>

              <div className="flex items-center justify-between">
                <p className="text-sm text-muted-foreground">
                  Showing {skip + 1}–{skip + runs.length} of {total}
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
            </>
          )}
        </>
      )}

      {tab === "conversations" && (
        <SavedConversationList
          onCreateRun={(id) => {
            setPreselectedConvId(id)
            setCreateRunOpen(true)
          }}
        />
      )}

      {tab === "suites" && <TestSuiteSection />}

      {tab === "weak-spots" && <WeakSpotsView />}

      {tab === "trends" && (
        <div className="space-y-4">
          <Card>
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-4">
              <div>
                <CardTitle>Score Trends</CardTitle>
                <CardDescription>Average judge score per agent over time (scale 0–5)</CardDescription>
              </div>
              <select
                value={trendDays}
                onChange={(e) => setTrendDays(Number(e.target.value))}
                className="h-9 rounded-md border border-input bg-background px-3 text-sm ring-offset-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <option value={7}>Last 7 days</option>
                <option value={30}>Last 30 days</option>
                <option value={90}>Last 90 days</option>
              </select>
            </CardHeader>
            <CardContent>
              {trendsLoading ? (
                <div className="flex justify-center py-12">
                  <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
                </div>
              ) : (
                <ScoreTrendsChart dataPoints={trendsData?.data_points ?? []} />
              )}
            </CardContent>
          </Card>
        </div>
      )}

      <PermissionGate permission="agents:edit">
        <CreateRunForm
          open={createRunOpen}
          onOpenChange={(open) => {
            setCreateRunOpen(open)
            if (!open) setPreselectedConvId(null)
          }}
          preselectedConversationId={preselectedConvId}
        />
      </PermissionGate>
    </div>
  )
}
