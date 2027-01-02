"use client"

import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  ChevronDown,
  ChevronRight,
  Copy,
  Check,
  Loader2,
  Plus,
  Trash2,
  Zap,
  AlertTriangle,
} from "lucide-react"
import { webhooksApi } from "@/lib/api/webhooks"
import type { Webhook, WebhookCreateResponse, WebhookDelivery, WebhookTestResult } from "@/lib/types/webhook"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { NeedsPermission } from "@/components/auth/NeedsPermission"
import { usePermissions } from "@/lib/hooks/usePermissions"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"

const VALID_EVENTS = [
  "conversation.ended",
  "evaluation.run.completed",
  "check.completed",
  "evaluation.score.below_threshold",
  "monitoring.error_rate.spike",
  "agent.updated",
  "webhook.delivery_failed",
  "quota.threshold_reached",
]

function formatDate(iso: string | null): string {
  if (!iso) return "—"
  return new Date(iso).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  })
}

function truncateUrl(url: string, max = 48): string {
  return url.length > max ? url.slice(0, max) + "…" : url
}

function StatusChip({ status }: { status: string }) {
  const base = "inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium"
  if (status === "delivered")
    return <span className={`${base} bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400`}>delivered</span>
  if (status === "failed")
    return <span className={`${base} bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400`}>failed</span>
  return <span className={`${base} bg-muted text-muted-foreground`}>{status}</span>
}

function DeliveriesPanel({ webhookId }: { webhookId: string }) {
  const { data: deliveries = [], isLoading } = useQuery({
    queryKey: ["webhook-deliveries", webhookId],
    queryFn: () => webhooksApi.listDeliveries(webhookId).then((r) => r.data),
  })

  if (isLoading) {
    return (
      <div className="flex items-center gap-2 py-2 text-xs text-muted-foreground">
        <Loader2 className="h-3 w-3 animate-spin" /> Loading deliveries…
      </div>
    )
  }
  if (deliveries.length === 0) {
    return <p className="py-2 text-xs text-muted-foreground">No deliveries yet.</p>
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead>
          <tr className="border-b text-muted-foreground">
            <th className="py-1.5 pr-3 text-left font-medium">Event</th>
            <th className="py-1.5 pr-3 text-left font-medium">Status</th>
            <th className="py-1.5 pr-3 text-left font-medium">Code</th>
            <th className="py-1.5 text-left font-medium">When</th>
          </tr>
        </thead>
        <tbody>
          {deliveries.map((d: WebhookDelivery) => (
            <tr key={d.id} className="border-b last:border-0">
              <td className="py-1.5 pr-3 font-mono">{d.event}</td>
              <td className="py-1.5 pr-3">
                <StatusChip status={d.status} />
              </td>
              <td className="py-1.5 pr-3 text-muted-foreground">{d.response_code ?? "—"}</td>
              <td className="py-1.5 text-muted-foreground">{formatDate(d.delivered_at ?? d.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

interface AddFormState {
  name: string
  url: string
  events: string[]
}

const EMPTY_FORM: AddFormState = { name: "", url: "", events: [] }

export function WebhooksCard() {
  const canManage = usePermissions().hasPermission("org:manage")
  const queryClient = useQueryClient()
  const [showForm, setShowForm] = useState(false)
  const [form, setForm] = useState<AddFormState>(EMPTY_FORM)
  const [formError, setFormError] = useState<string | null>(null)
  const [revealed, setRevealed] = useState<WebhookCreateResponse | null>(null)
  const [copied, setCopied] = useState(false)
  const [expandedId, setExpandedId] = useState<string | null>(null)
  const [testResults, setTestResults] = useState<Record<string, WebhookTestResult>>({})
  const [pendingDelete, setPendingDelete] = useState<string | null>(null)

  const { data: webhooks = [], isLoading } = useQuery({
    queryKey: ["webhooks"],
    queryFn: () => webhooksApi.list().then((r) => r.data),
  })

  const invalidate = () => queryClient.invalidateQueries({ queryKey: ["webhooks"] })

  const createMutation = useMutation({
    mutationFn: () =>
      webhooksApi.create({ name: form.name.trim(), url: form.url.trim(), events: form.events }),
    onSuccess: (res) => {
      invalidate()
      setShowForm(false)
      setForm(EMPTY_FORM)
      setFormError(null)
      setRevealed(res.data)
    },
    onError: (err: any) => {
      setFormError(err?.response?.data?.detail ?? "Failed to create webhook.")
    },
  })

  const toggleMutation = useMutation({
    mutationFn: ({ id, enabled }: { id: string; enabled: boolean }) =>
      webhooksApi.update(id, { enabled }),
    onSuccess: invalidate,
  })

  const deleteMutation = useMutation({
    mutationFn: (id: string) => webhooksApi.delete(id),
    onSuccess: () => {
      invalidate()
      setPendingDelete(null)
    },
  })

  const testMutation = useMutation({
    mutationFn: (id: string) => webhooksApi.test(id).then((r) => r.data),
    onSuccess: (data, id) => {
      setTestResults((prev) => ({ ...prev, [id]: data }))
    },
    onError: (err: any, id) => {
      setTestResults((prev) => ({
        ...prev,
        [id]: {
          status_code: err?.response?.status ?? null,
          response_body: err?.response?.data?.detail ?? String(err),
          latency_ms: 0,
          delivered: false,
        },
      }))
    },
  })

  const handleCopy = () => {
    if (!revealed) return
    navigator.clipboard.writeText(revealed.plaintext_secret)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  const toggleEvent = (event: string) => {
    setForm((prev) => ({
      ...prev,
      events: prev.events.includes(event)
        ? prev.events.filter((e) => e !== event)
        : [...prev.events, event],
    }))
  }

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!form.name.trim()) { setFormError("Name is required."); return }
    if (!form.url.trim()) { setFormError("URL is required."); return }
    if (form.events.length === 0) { setFormError("Select at least one event."); return }
    setFormError(null)
    createMutation.mutate()
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Webhooks</CardTitle>
        <CardDescription>
          Receive signed HTTP POST notifications when platform events fire.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">

        {/* One-time secret reveal */}
        {revealed && (
          <div className="rounded-md border border-amber-300 bg-amber-50 dark:bg-amber-950/30 p-4 space-y-3">
            <p className="text-sm font-medium text-amber-800 dark:text-amber-300">
              Copy this secret now — it will not be shown again. Use it to verify{" "}
              <code className="font-mono text-xs">X-Apex-Signature</code>.
            </p>
            <div className="flex items-center gap-2">
              <code className="flex-1 rounded border bg-background px-3 py-1.5 text-xs font-mono break-all select-all">
                {revealed.plaintext_secret}
              </code>
              <Button type="button" size="icon" variant="outline" onClick={handleCopy}>
                {copied ? <Check className="h-4 w-4 text-green-600" /> : <Copy className="h-4 w-4" />}
              </Button>
            </div>
            <Button type="button" size="sm" variant="outline" onClick={() => setRevealed(null)}>
              I&apos;ve saved it
            </Button>
          </div>
        )}

        {/* Webhook list */}
        {isLoading ? (
          <div className="flex items-center gap-2 text-sm text-muted-foreground py-2">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading…
          </div>
        ) : webhooks.length === 0 && !showForm ? (
          <p className="text-sm text-muted-foreground">No webhooks configured yet.</p>
        ) : (
          <div className="divide-y rounded-md border">
            {webhooks.map((w: Webhook) => (
              <div key={w.id} className="p-3 space-y-2">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0 space-y-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-medium text-sm">{w.name}</span>
                      {w.enabled ? (
                        <span className="rounded-full bg-green-100 px-2 py-0.5 text-xs text-green-700 dark:bg-green-900/30 dark:text-green-400">
                          active
                        </span>
                      ) : (
                        <span className="rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground">
                          disabled
                        </span>
                      )}
                      {w.failure_count > 0 && (
                        <span className="flex items-center gap-1 rounded-full bg-red-100 px-2 py-0.5 text-xs text-red-700 dark:bg-red-900/30 dark:text-red-400">
                          <AlertTriangle className="h-3 w-3" />
                          {w.failure_count} failure{w.failure_count !== 1 ? "s" : ""}
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-muted-foreground font-mono">{truncateUrl(w.url)}</p>
                    <div className="flex flex-wrap gap-1">
                      {w.events.map((ev) => (
                        <span
                          key={ev}
                          className="rounded bg-muted px-1.5 py-0.5 text-xs font-mono text-muted-foreground"
                        >
                          {ev}
                        </span>
                      ))}
                    </div>
                  </div>

                  <div className="flex items-center gap-1 shrink-0">
                    {canManage && (
                    <>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      className="text-xs h-7 px-2"
                      disabled={testMutation.isPending}
                      onClick={() => testMutation.mutate(w.id)}
                    >
                      {testMutation.isPending && testMutation.variables === w.id ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        <Zap className="h-3 w-3" />
                      )}
                      <span className="ml-1">Test</span>
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      className="text-xs h-7 px-2"
                      disabled={toggleMutation.isPending}
                      onClick={() => toggleMutation.mutate({ id: w.id, enabled: !w.enabled })}
                    >
                      {w.enabled ? "Disable" : "Enable"}
                    </Button>
                    {pendingDelete === w.id ? (
                      <>
                        <Button
                          type="button"
                          variant="destructive"
                          size="sm"
                          className="text-xs h-7 px-2"
                          disabled={deleteMutation.isPending}
                          onClick={() => deleteMutation.mutate(w.id)}
                        >
                          {deleteMutation.isPending ? (
                            <Loader2 className="h-3 w-3 animate-spin" />
                          ) : (
                            "Confirm"
                          )}
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          className="text-xs h-7 px-2"
                          onClick={() => setPendingDelete(null)}
                        >
                          Cancel
                        </Button>
                      </>
                    ) : (
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        className="h-7 w-7 text-muted-foreground hover:text-destructive"
                        onClick={() => setPendingDelete(w.id)}
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    )}
                    </>
                    )}
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      className="h-7 w-7"
                      onClick={() => setExpandedId(expandedId === w.id ? null : w.id)}
                    >
                      {expandedId === w.id ? (
                        <ChevronDown className="h-4 w-4" />
                      ) : (
                        <ChevronRight className="h-4 w-4" />
                      )}
                    </Button>
                  </div>
                </div>

                {/* Test result inline */}
                {testResults[w.id] && (
                  <div
                    className={`rounded border p-2 text-xs ${
                      testResults[w.id].delivered
                        ? "border-green-300 bg-green-50 dark:bg-green-950/30"
                        : "border-red-300 bg-red-50 dark:bg-red-950/30"
                    }`}
                  >
                    <span className="font-medium">
                      Test: HTTP {testResults[w.id].status_code ?? "error"} ·{" "}
                      {testResults[w.id].latency_ms.toFixed(0)}ms
                    </span>
                    {testResults[w.id].response_body && (
                      <pre className="mt-1 overflow-x-auto whitespace-pre-wrap break-all text-muted-foreground">
                        {testResults[w.id].response_body}
                      </pre>
                    )}
                  </div>
                )}

                {/* Deliveries panel */}
                {expandedId === w.id && (
                  <div className="pt-1 pl-1">
                    <p className="text-xs font-medium text-muted-foreground mb-1.5">Recent deliveries</p>
                    <DeliveriesPanel webhookId={w.id} />
                  </div>
                )}
              </div>
            ))}
          </div>
        )}

        {/* Inline add form */}
        {showForm ? (
          <form onSubmit={handleSubmit} className="rounded-md border p-4 space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="wh-name">Name</Label>
              <Input
                id="wh-name"
                placeholder="e.g. Production alerts"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="wh-url">URL</Label>
              <Input
                id="wh-url"
                type="url"
                placeholder="https://yourserver.example/webhooks/apex"
                value={form.url}
                onChange={(e) => setForm({ ...form, url: e.target.value })}
              />
            </div>
            <div className="space-y-1.5">
              <Label>Events</Label>
              <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                {VALID_EVENTS.map((ev) => (
                  <label
                    key={ev}
                    className="flex items-center gap-2 rounded border px-3 py-2 text-xs cursor-pointer hover:bg-muted/50"
                  >
                    <input
                      type="checkbox"
                      checked={form.events.includes(ev)}
                      onChange={() => toggleEvent(ev)}
                      className="h-3.5 w-3.5 accent-primary"
                    />
                    <span className="font-mono">{ev}</span>
                  </label>
                ))}
              </div>
            </div>
            {formError && <p className="text-sm text-destructive">{formError}</p>}
            <div className="flex gap-2">
              <Button type="submit" size="sm" disabled={createMutation.isPending}>
                {createMutation.isPending && <Loader2 className="mr-2 h-3 w-3 animate-spin" />}
                Create webhook
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => {
                  setShowForm(false)
                  setForm(EMPTY_FORM)
                  setFormError(null)
                }}
              >
                Cancel
              </Button>
            </div>
          </form>
        ) : canManage ? (
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => setShowForm(true)}
          >
            <Plus className="mr-2 h-4 w-4" />
            Add webhook
          </Button>
        ) : (
          <NeedsPermission permission="org:manage" what="add, test, enable or delete webhooks (read-only list)" />
        )}
      </CardContent>
    </Card>
  )
}
