"use client"

import * as React from "react"
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query"
import { Plus, Play, GitCompare, Trash2, Loader2, ChevronDown, ChevronRight } from "lucide-react"
import { PermissionGate } from "@/components/auth/PermissionGate"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { Input } from "@/components/ui/input"
import { evaluationApi } from "@/lib/api/evaluation"
import type { TestSuite, SuiteRunListItem } from "@/lib/types/evaluation"
import { SuiteCompareTable } from "./SuiteCompareTable"

function StatusBadge({ status }: { status: string }) {
  const cls =
    status === "completed"
      ? "bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400"
      : status === "failed"
        ? "bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400"
        : status === "running"
          ? "bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-400"
          : "bg-muted text-muted-foreground"
  return (
    <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${cls}`}>
      {status}
    </span>
  )
}

// --- Create suite dialog ---

interface CreateSuiteDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
}

function CreateSuiteDialog({ open, onOpenChange }: CreateSuiteDialogProps) {
  const queryClient = useQueryClient()
  const [name, setName] = React.useState("")

  const { data: convsData } = useQuery({
    queryKey: ["saved-conversations-for-suite"],
    queryFn: async () => {
      const res = await evaluationApi.listSavedConversations({ limit: 200 })
      return res.data
    },
    enabled: open,
  })

  const [selectedIds, setSelectedIds] = React.useState<Set<string>>(new Set())

  const createMutation = useMutation({
    mutationFn: () =>
      evaluationApi.createTestSuite({
        name,
        saved_conversation_ids: Array.from(selectedIds),
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["test-suites"] })
      setName("")
      setSelectedIds(new Set())
      onOpenChange(false)
    },
  })

  const toggle = (id: string) =>
    setSelectedIds((prev) => {
      const next = new Set(prev)
      next.has(id) ? next.delete(id) : next.add(id)
      return next
    })

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>Create test suite</DialogTitle>
        </DialogHeader>
        <div className="space-y-4 py-2">
          <div className="space-y-2">
            <Label htmlFor="suite-name">Name</Label>
            <Input
              id="suite-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. HR agent golden set"
            />
          </div>
          <div className="space-y-2">
            <Label>Conversations ({selectedIds.size} selected)</Label>
            <div className="max-h-48 overflow-y-auto rounded-md border divide-y">
              {(convsData?.items ?? []).map((conv) => (
                <label
                  key={conv.id}
                  className="flex items-center gap-3 px-3 py-2 cursor-pointer hover:bg-muted/50"
                >
                  <input
                    type="checkbox"
                    checked={selectedIds.has(conv.id)}
                    onChange={() => toggle(conv.id)}
                    className="h-4 w-4"
                  />
                  <span className="text-sm truncate">{conv.label}</span>
                </label>
              ))}
              {(convsData?.items ?? []).length === 0 && (
                <p className="px-3 py-4 text-sm text-muted-foreground">No saved conversations yet.</p>
              )}
            </div>
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button
            disabled={!name.trim() || selectedIds.size === 0 || createMutation.isPending}
            onClick={() => createMutation.mutate()}
          >
            {createMutation.isPending && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
            Create
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

// --- Run suite dialog ---

interface RunSuiteDialogProps {
  suite: TestSuite
  open: boolean
  onOpenChange: (open: boolean) => void
  onRunStarted: (runId: string) => void
}

function RunSuiteDialog({ suite, open, onOpenChange, onRunStarted }: RunSuiteDialogProps) {
  const { data: judgeConfigs } = useQuery({
    queryKey: ["judge-configs-for-run"],
    queryFn: async () => {
      const res = await evaluationApi.listJudgeConfigs({ limit: 100 })
      return res.data
    },
    enabled: open,
  })

  const [judgeConfigId, setJudgeConfigId] = React.useState("")

  const runMutation = useMutation({
    mutationFn: () =>
      evaluationApi.runTestSuite(suite.id, { judge_config_id: judgeConfigId || undefined }),
    onSuccess: (res) => {
      onRunStarted(res.data.run_id)
      onOpenChange(false)
    },
  })

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-sm">
        <DialogHeader>
          <DialogTitle>Run &ldquo;{suite.name}&rdquo;</DialogTitle>
        </DialogHeader>
        <div className="space-y-2 py-2">
          <Label htmlFor="judge-config">Judge config</Label>
          <select
            id="judge-config"
            value={judgeConfigId}
            onChange={(e) => setJudgeConfigId(e.target.value)}
            className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <option value="">Select a judge config…</option>
            {(judgeConfigs?.items ?? []).map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </select>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button
            disabled={!judgeConfigId || runMutation.isPending}
            onClick={() => runMutation.mutate()}
          >
            {runMutation.isPending && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
            Run suite
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

// --- Suite card ---

interface SuiteCardProps {
  suite: TestSuite
  onDelete: (id: string) => void
}

function SuiteCard({ suite, onDelete }: SuiteCardProps) {
  const queryClient = useQueryClient()
  const [expanded, setExpanded] = React.useState(false)
  const [runDialogOpen, setRunDialogOpen] = React.useState(false)
  const [compareState, setCompareState] = React.useState<{
    newRunId: string
    baselineRunId: string
  } | null>(null)

  const { data: runs, refetch: refetchRuns } = useQuery({
    queryKey: ["suite-runs", suite.id],
    queryFn: async () => {
      const res = await evaluationApi.listSuiteRuns(suite.id)
      return res.data
    },
    enabled: expanded,
    refetchInterval: (query) => {
      const data = query.state.data as SuiteRunListItem[] | undefined
      return data?.some((r) => r.status === "pending" || r.status === "running") ? 3000 : false
    },
  })

  const completedRuns = (runs ?? []).filter((r) => r.status === "completed")

  const handleRunStarted = (runId: string) => {
    setExpanded(true)
    void refetchRuns()
    void queryClient.invalidateQueries({ queryKey: ["suite-runs", suite.id] })
  }

  return (
    <Card>
      <CardHeader className="pb-2">
        <div className="flex items-start justify-between gap-2">
          <div className="flex-1 min-w-0">
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              className="flex items-center gap-1 text-left"
            >
              {expanded ? (
                <ChevronDown className="h-4 w-4 shrink-0 text-muted-foreground" />
              ) : (
                <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground" />
              )}
              <CardTitle className="text-base">{suite.name}</CardTitle>
            </button>
            <CardDescription className="mt-0.5 ml-5">
              {suite.saved_conversation_ids.length} conversation{suite.saved_conversation_ids.length !== 1 ? "s" : ""}
            </CardDescription>
          </div>
          <PermissionGate permission="agents:edit">
          <div className="flex gap-1 shrink-0">
            <Button size="sm" variant="outline" onClick={() => setRunDialogOpen(true)}>
              <Play className="h-3.5 w-3.5 mr-1" />
              Run
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => onDelete(suite.id)}
              className="text-muted-foreground hover:text-destructive"
            >
              <Trash2 className="h-3.5 w-3.5" />
            </Button>
          </div>
          </PermissionGate>
        </div>
      </CardHeader>

      {expanded && (
        <CardContent className="space-y-4 pt-0">
          <div>
            <p className="text-xs font-medium text-muted-foreground uppercase tracking-wide mb-2">Runs</p>
            {!runs ? (
              <div className="flex justify-center py-4">
                <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
              </div>
            ) : runs.length === 0 ? (
              <p className="text-sm text-muted-foreground">No runs yet. Click Run to start one.</p>
            ) : (
              <div className="space-y-1">
                {runs.map((run) => (
                  <div key={run.id} className="flex items-center justify-between text-sm rounded-md px-2 py-1.5 hover:bg-muted/50">
                    <div className="flex items-center gap-2 min-w-0">
                      <StatusBadge status={run.status} />
                      <span className="truncate text-muted-foreground">
                        {run.name ?? run.id.slice(0, 8) + "…"}
                      </span>
                      {run.score_count > 0 && (
                        <span className="text-xs text-muted-foreground">
                          {run.score_count} score{run.score_count !== 1 ? "s" : ""}
                        </span>
                      )}
                    </div>
                    <span className="text-xs text-muted-foreground shrink-0 ml-2">
                      {new Date(run.created_at).toLocaleDateString()}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>

          {completedRuns.length >= 2 && (
            <div>
              <p className="text-xs font-medium text-muted-foreground uppercase tracking-wide mb-2">Compare runs</p>
              <div className="flex items-end gap-2 flex-wrap">
                <div className="space-y-1">
                  <Label className="text-xs">Baseline</Label>
                  <select
                    className="h-8 rounded-md border border-input bg-background px-2 text-xs focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                    value={compareState?.baselineRunId ?? ""}
                    onChange={(e) =>
                      setCompareState((s) => ({ newRunId: s?.newRunId ?? "", baselineRunId: e.target.value }))
                    }
                  >
                    <option value="">Select…</option>
                    {completedRuns.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.name ?? r.id.slice(0, 8)} — {new Date(r.created_at).toLocaleDateString()}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="space-y-1">
                  <Label className="text-xs">New run</Label>
                  <select
                    className="h-8 rounded-md border border-input bg-background px-2 text-xs focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                    value={compareState?.newRunId ?? ""}
                    onChange={(e) =>
                      setCompareState((s) => ({ baselineRunId: s?.baselineRunId ?? "", newRunId: e.target.value }))
                    }
                  >
                    <option value="">Select…</option>
                    {completedRuns.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.name ?? r.id.slice(0, 8)} — {new Date(r.created_at).toLocaleDateString()}
                      </option>
                    ))}
                  </select>
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={!compareState?.newRunId || !compareState?.baselineRunId}
                  onClick={() => {}}
                  className="h-8"
                >
                  <GitCompare className="h-3.5 w-3.5 mr-1" />
                  Compare
                </Button>
              </div>

              {compareState?.newRunId && compareState?.baselineRunId && (
                <div className="mt-4">
                  <SuiteCompareTable
                    suiteId={suite.id}
                    newRunId={compareState.newRunId}
                    baselineRunId={compareState.baselineRunId}
                  />
                </div>
              )}
            </div>
          )}
        </CardContent>
      )}

      <RunSuiteDialog
        suite={suite}
        open={runDialogOpen}
        onOpenChange={setRunDialogOpen}
        onRunStarted={handleRunStarted}
      />
    </Card>
  )
}

// --- Main section ---

export function TestSuiteSection() {
  const queryClient = useQueryClient()
  const [createOpen, setCreateOpen] = React.useState(false)

  const { data, isLoading } = useQuery({
    queryKey: ["test-suites"],
    queryFn: async () => {
      const res = await evaluationApi.listTestSuites()
      return res.data
    },
  })

  const deleteMutation = useMutation({
    mutationFn: (id: string) => evaluationApi.deleteTestSuite(id),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["test-suites"] }),
  })

  const suites = data?.items ?? []

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <p className="text-sm text-muted-foreground">
          Group saved conversations into suites and run them together to catch regressions.
        </p>
        <PermissionGate permission="agents:edit">
          <Button size="sm" onClick={() => setCreateOpen(true)}>
            <Plus className="h-4 w-4 mr-1" />
            New suite
          </Button>
        </PermissionGate>
      </div>

      {isLoading && (
        <div className="flex justify-center py-12">
          <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
        </div>
      )}

      {!isLoading && suites.length === 0 && (
        <Card>
          <CardContent className="pt-6">
            <div className="flex flex-col items-center justify-center py-8 text-center">
              <p className="text-muted-foreground mb-4">No test suites yet.</p>
              <PermissionGate permission="agents:edit">
                <Button size="sm" onClick={() => setCreateOpen(true)}>
                  <Plus className="h-4 w-4 mr-1" />
                  Create your first suite
                </Button>
              </PermissionGate>
            </div>
          </CardContent>
        </Card>
      )}

      {suites.map((suite) => (
        <SuiteCard
          key={suite.id}
          suite={suite}
          onDelete={(id) => deleteMutation.mutate(id)}
        />
      ))}

      <CreateSuiteDialog open={createOpen} onOpenChange={setCreateOpen} />
    </div>
  )
}
