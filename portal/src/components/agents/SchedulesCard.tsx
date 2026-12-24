"use client"

import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { schedulesApi } from "@/lib/api/agents"
import type { Schedule } from "@/lib/types/agent"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Loader2, Plus, Trash2, CalendarClock } from "lucide-react"

function formatDate(iso: string | null): string {
  if (!iso) return "—"
  const d = new Date(iso)
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  })
}

const EMPTY_FORM = {
  name: "",
  cron_expression: "",
  message: "",
  enabled: true,
}

interface Props {
  agentId: string
}

export function SchedulesCard({ agentId }: Props) {
  const queryClient = useQueryClient()
  const [showForm, setShowForm] = useState(false)
  const [form, setForm] = useState(EMPTY_FORM)
  const [formError, setFormError] = useState<string | null>(null)

  const { data: schedules = [], isLoading } = useQuery({
    queryKey: ["schedules", agentId],
    queryFn: () => schedulesApi.list(agentId).then((r) => r.data),
    enabled: !!agentId,
  })

  const invalidate = () => queryClient.invalidateQueries({ queryKey: ["schedules", agentId] })

  const createMutation = useMutation({
    mutationFn: () =>
      schedulesApi.create(agentId, {
        name: form.name.trim(),
        cron_expression: form.cron_expression.trim(),
        trigger_payload: { message: form.message.trim() },
        enabled: form.enabled,
      }),
    onSuccess: () => {
      invalidate()
      setShowForm(false)
      setForm(EMPTY_FORM)
      setFormError(null)
    },
    onError: (err: any) => {
      setFormError(err?.response?.data?.detail ?? "Failed to create schedule")
    },
  })

  const toggleMutation = useMutation({
    mutationFn: (s: Schedule) =>
      schedulesApi.update(agentId, s.id, { enabled: !s.enabled }),
    onSuccess: invalidate,
  })

  const deleteMutation = useMutation({
    mutationFn: (scheduleId: string) => schedulesApi.delete(agentId, scheduleId),
    onSuccess: invalidate,
  })

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    setFormError(null)
    if (!form.name.trim()) return setFormError("Name is required")
    if (!form.cron_expression.trim()) return setFormError("Cron expression is required")
    if (!form.message.trim()) return setFormError("Message is required")
    createMutation.mutate()
  }

  return (
    <Card className="max-w-2xl">
      <CardHeader className="flex flex-row items-start justify-between">
        <div>
          <CardTitle>Schedules</CardTitle>
          <CardDescription>
            Run this agent automatically on a cron schedule — daily digests, weekly reports, and more.
          </CardDescription>
        </div>
        {!showForm && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => setShowForm(true)}
            className="shrink-0"
          >
            <Plus className="h-4 w-4 mr-1" />
            Add schedule
          </Button>
        )}
      </CardHeader>

      <CardContent className="space-y-4">
        {isLoading ? (
          <div className="flex items-center gap-2 text-muted-foreground text-sm">
            <Loader2 className="h-4 w-4 animate-spin" />
            Loading…
          </div>
        ) : schedules.length === 0 && !showForm ? (
          <div className="flex flex-col items-center gap-2 py-6 text-center text-muted-foreground">
            <CalendarClock className="h-8 w-8 opacity-40" />
            <p className="text-sm">No schedules yet. Add one to automate this agent.</p>
          </div>
        ) : (
          <div className="space-y-2">
            {schedules.map((s) => (
              <div
                key={s.id}
                className="flex items-start gap-3 rounded-md border p-3"
              >
                <div className="flex-1 min-w-0 space-y-0.5">
                  <p className="text-sm font-medium truncate">{s.name}</p>
                  <p className="text-xs text-muted-foreground font-mono">{s.cron_expression}</p>
                  {s.trigger_payload?.message && (
                    <p className="text-xs text-muted-foreground truncate">
                      &ldquo;{s.trigger_payload.message}&rdquo;
                    </p>
                  )}
                  <div className="flex gap-3 pt-0.5">
                    <span className="text-xs text-muted-foreground">
                      Next: <span className="text-foreground">{formatDate(s.next_run_at)}</span>
                    </span>
                    {s.last_run_at && (
                      <span className="text-xs text-muted-foreground">
                        Last: <span className="text-foreground">{formatDate(s.last_run_at)}</span>
                      </span>
                    )}
                  </div>
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  {/* Enabled toggle */}
                  <button
                    type="button"
                    role="switch"
                    aria-checked={s.enabled}
                    disabled={toggleMutation.isPending}
                    onClick={() => toggleMutation.mutate(s)}
                    className={`relative inline-flex h-5 w-9 items-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50 ${
                      s.enabled ? "bg-primary" : "bg-input"
                    }`}
                  >
                    <span
                      className={`inline-block h-3 w-3 transform rounded-full bg-background transition-transform ${
                        s.enabled ? "translate-x-5" : "translate-x-1"
                      }`}
                    />
                  </button>

                  {/* Delete */}
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="h-7 w-7 text-muted-foreground hover:text-destructive"
                    disabled={deleteMutation.isPending}
                    onClick={() => deleteMutation.mutate(s.id)}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}

        {/* Inline create form */}
        {showForm && (
          <form onSubmit={handleSubmit} className="rounded-md border p-4 space-y-4">
            <p className="text-sm font-medium">New schedule</p>

            <div className="space-y-1.5">
              <Label htmlFor="sched-name">Name</Label>
              <Input
                id="sched-name"
                placeholder="e.g. Weekly sales digest"
                value={form.name}
                onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="sched-cron">Cron expression</Label>
              <Input
                id="sched-cron"
                placeholder="0 9 * * 1"
                value={form.cron_expression}
                onChange={(e) => setForm((f) => ({ ...f, cron_expression: e.target.value }))}
                className="font-mono"
              />
              <p className="text-xs text-muted-foreground">
                Standard 5-field cron: minute hour day month weekday.{" "}
                <span className="font-mono">0 9 * * 1</span> = every Monday 9 am.
              </p>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="sched-msg">Message to send</Label>
              <textarea
                id="sched-msg"
                rows={2}
                placeholder="Generate the weekly sales digest"
                value={form.message}
                onChange={(e) => setForm((f) => ({ ...f, message: e.target.value }))}
                className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring resize-none"
              />
              <p className="text-xs text-muted-foreground">
                Sent verbatim to the agent on each trigger.
              </p>
            </div>

            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  role="switch"
                  aria-checked={form.enabled}
                  onClick={() => setForm((f) => ({ ...f, enabled: !f.enabled }))}
                  className={`relative inline-flex h-5 w-9 items-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${
                    form.enabled ? "bg-primary" : "bg-input"
                  }`}
                >
                  <span
                    className={`inline-block h-3 w-3 transform rounded-full bg-background transition-transform ${
                      form.enabled ? "translate-x-5" : "translate-x-1"
                    }`}
                  />
                </button>
                <span className="text-sm text-muted-foreground">
                  {form.enabled ? "Enabled" : "Disabled"}
                </span>
              </div>

              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setShowForm(false)
                    setForm(EMPTY_FORM)
                    setFormError(null)
                  }}
                >
                  Cancel
                </Button>
                <Button type="submit" size="sm" disabled={createMutation.isPending}>
                  {createMutation.isPending ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    "Save"
                  )}
                </Button>
              </div>
            </div>

            {formError && (
              <p className="text-sm text-destructive">{formError}</p>
            )}
          </form>
        )}
      </CardContent>
    </Card>
  )
}
