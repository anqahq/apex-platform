"use client"

import { useState } from "react"
import { useParams } from "next/navigation"
import Link from "next/link"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowLeft, Loader2, Rocket } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { checksApi } from "@/lib/api/checks"
import { checkNote, formatDelta, formatScore, sortCheckItems } from "@/lib/checks"
import { usePermissions } from "@/lib/hooks/usePermissions"
import type { CheckItem } from "@/lib/types/check"

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <p className="text-xs uppercase tracking-wide text-muted-foreground">{label}</p>
      <p className="text-2xl font-semibold">{value}</p>
    </div>
  )
}

function Answer({ title, text, score }: { title: string; text: string | null; score: number | null }) {
  return (
    <div className="rounded border p-3">
      <p className="mb-1 text-xs font-medium text-muted-foreground">
        {title} · score {formatScore(score)}
      </p>
      <p className="whitespace-pre-wrap text-sm">{text ?? "No answer recorded"}</p>
    </div>
  )
}

function ItemRow({ item }: { item: CheckItem }) {
  const tone = item.regressed
    ? "border-red-300 dark:border-red-900"
    : item.errored
      ? "border-amber-300 dark:border-amber-900"
      : ""
  return (
    <Card className={tone}>
      <CardHeader className="pb-2">
        <CardTitle className="flex items-center justify-between text-base">
          <span>{item.label}</span>
          <span className="text-sm font-normal">
            {item.regressed ? "Regressed · " : item.errored ? "No score · " : ""}
            {formatDelta(item.delta)}
          </span>
        </CardTitle>
        {item.error && <CardDescription>{item.error}</CardDescription>}
      </CardHeader>
      <CardContent className="grid gap-3 md:grid-cols-2">
        <Answer title="Before (live)" text={item.baseline_answer} score={item.baseline_avg_score} />
        <Answer title="After (draft)" text={item.new_answer} score={item.new_avg_score} />
      </CardContent>
    </Card>
  )
}

export default function CheckPage() {
  const { checkId } = useParams<{ checkId: string }>()
  const queryClient = useQueryClient()
  const { hasPermission } = usePermissions()
  const [confirmOpen, setConfirmOpen] = useState(false)

  const { data: check, isLoading, error } = useQuery({
    queryKey: ["check", checkId],
    queryFn: () => checksApi.get(checkId).then((r) => r.data),
    refetchInterval: (q) => (q.state.data?.status === "running" ? 3000 : false),
  })

  const { data: suite } = useQuery({
    queryKey: ["test-suite", check?.suite_id],
    queryFn: () => checksApi.getSuite(check!.suite_id).then((r) => r.data),
    enabled: !!check,
  })

  const ship = useMutation({
    mutationFn: () => checksApi.shipDraft(suite!.agent_id!, checkNote(checkId)),
    onSuccess: () => {
      setConfirmOpen(false)
      queryClient.invalidateQueries({ queryKey: ["agent", suite?.agent_id] })
      queryClient.invalidateQueries({ queryKey: ["agent-versions", suite?.agent_id] })
    },
  })

  if (isLoading) return <Loader2 className="m-8 h-6 w-6 animate-spin" />
  if (error || !check) return <p className="p-8 text-sm text-destructive">Check not found.</p>

  const canShip =
    hasPermission("agents:edit") && check.target === "draft" && !!suite?.agent_id && check.status === "completed"
  const failed = check.passed === false
  const verdict =
    check.status === "running" ? "Running…" : check.status === "failed" ? "Failed to run" : check.passed ? "Passed" : "Failed"

  return (
    <div className="space-y-6 p-6">
      <Link href="/evaluation" className="inline-flex items-center text-sm text-muted-foreground hover:underline">
        <ArrowLeft className="mr-1 h-4 w-4" /> Evaluation
      </Link>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center justify-between">
            <span>
              Check of {check.target} · {verdict}
            </span>
            {canShip && (
              <Button onClick={() => setConfirmOpen(true)} disabled={ship.isPending}>
                <Rocket className="mr-2 h-4 w-4" /> Ship draft
              </Button>
            )}
          </CardTitle>
          {suite && <CardDescription>Suite: {suite.name}</CardDescription>}
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid grid-cols-3 gap-4">
            <Stat label="Before" value={formatScore(check.baseline_overall)} />
            <Stat label="After" value={formatScore(check.new_overall)} />
            <Stat label="Change" value={formatDelta(check.delta)} />
          </div>
          {(check.reasons.length > 0 || check.error) && (
            <ul className="list-disc pl-5 text-sm text-red-700 dark:text-red-400">
              {check.error && <li>{check.error}</li>}
              {check.reasons.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          )}
          {ship.isSuccess && <p className="text-sm text-green-700">Draft shipped.</p>}
          {ship.isError && <p className="text-sm text-destructive">Could not ship the draft.</p>}
        </CardContent>
      </Card>

      <div className="space-y-3">
        {sortCheckItems(check.items).map((item) => (
          <ItemRow key={item.saved_conversation_id} item={item} />
        ))}
      </div>

      <Dialog open={confirmOpen} onOpenChange={setConfirmOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>{failed ? "Ship a draft that failed its check?" : "Ship draft?"}</DialogTitle>
          </DialogHeader>
          {failed && (
            <div className="text-sm">
              <p className="mb-2">These thresholds were not met:</p>
              <ul className="list-disc pl-5 text-red-700 dark:text-red-400">
                {check.reasons.map((r) => (
                  <li key={r}>{r}</li>
                ))}
              </ul>
            </div>
          )}
          <p className="text-sm text-muted-foreground">
            The draft becomes the live agent; the current config is saved as a version first.
          </p>
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirmOpen(false)}>
              Cancel
            </Button>
            <Button variant={failed ? "destructive" : "default"} onClick={() => ship.mutate()} disabled={ship.isPending}>
              {ship.isPending ? "Shipping…" : failed ? "Ship anyway" : "Ship"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
