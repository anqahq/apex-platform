"use client"

import { useState } from "react"
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query"
import { ShieldAlert, Trash2 } from "lucide-react"
import { retentionApi, type RetentionUpdate } from "@/lib/api/retention"
import { useAuthStore } from "@/lib/store/authStore"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { NeedsPermission } from "@/components/auth/NeedsPermission"
import { usePermissions } from "@/lib/hooks/usePermissions"
import { Switch } from "@/components/ui/switch"
import { Label } from "@/components/ui/label"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog"

function DayInput({
  label,
  description,
  value,
  onChange,
}: {
  label: string
  description: string
  value: string
  onChange: (v: string) => void
}) {
  return (
    <div className="space-y-1">
      <label className="text-sm font-medium">{label}</label>
      <p className="text-xs text-muted-foreground">{description}</p>
      <Input
        type="number"
        min={1}
        placeholder="Keep forever"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-40"
      />
    </div>
  )
}

export default function RetentionPage() {
  const user = useAuthStore((s) => s.user)
  const qc = useQueryClient()
  const orgId = user?.currentOrgId ?? ""
  const canManage = usePermissions().hasPermission("org:manage")

  const { data, isLoading, error } = useQuery({
    queryKey: ["org-retention"],
    queryFn: () => retentionApi.getPolicy().then((r) => r.data),
  })

  const [convDays, setConvDays] = useState("")
  const [auditDays, setAuditDays] = useState("")
  const [evalDays, setEvalDays] = useState("")
  const [enabled, setEnabled] = useState(false)

  // Sync local state when data loads (only on first load)
  const [synced, setSynced] = useState(false)
  if (data && !synced) {
    setConvDays(data.retain_conversations_days?.toString() ?? "")
    setAuditDays(data.retain_audit_logs_days?.toString() ?? "")
    setEvalDays(data.retain_eval_scores_days?.toString() ?? "")
    setEnabled(data.enabled)
    setSynced(true)
  }

  const mutation = useMutation({
    mutationFn: (update: RetentionUpdate) => retentionApi.setPolicy(orgId, update),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["org-retention"] }),
  })

  function buildUpdate(overrideEnabled?: boolean): RetentionUpdate {
    return {
      retain_conversations_days: convDays ? parseInt(convDays, 10) : null,
      retain_audit_logs_days: auditDays ? parseInt(auditDays, 10) : null,
      retain_eval_scores_days: evalDays ? parseInt(evalDays, 10) : null,
      enabled: overrideEnabled ?? enabled,
    }
  }

  function handleSave() {
    mutation.mutate(buildUpdate())
  }

  function handleEnable() {
    setEnabled(true)
    mutation.mutate(buildUpdate(true))
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Trash2 className="h-6 w-6 text-primary" />
        <div>
          <h1 className="text-3xl font-bold">Retention Policies</h1>
          <p className="text-muted-foreground">
            Automatically delete data older than configured thresholds
          </p>
        </div>
      </div>

      <div className="rounded-lg border border-destructive/40 bg-destructive/5 p-4 flex gap-3">
        <ShieldAlert className="h-5 w-5 text-destructive mt-0.5 shrink-0" />
        <div className="text-sm text-destructive">
          <p className="font-semibold">Deletion is permanent and cannot be undone.</p>
          <p className="mt-1 text-destructive/80">
            Enabling retention policies will irreversibly delete conversations, audit logs, and
            evaluation data on a daily schedule. Leave a field blank to keep that resource type
            forever. Audit log retention cannot be set below the compliance floor configured by
            your administrator.
          </p>
        </div>
      </div>

      {isLoading && (
        <div className="text-muted-foreground text-sm py-8 text-center">Loading…</div>
      )}

      {error && (
        <div className="text-destructive text-sm py-4">
          Failed to load retention policy. Check that the feature is enabled (APEX_FEATURES) and you have access.
        </div>
      )}

      {!canManage && (
        <NeedsPermission permission="org:manage" what="change the retention policy (read-only view)" />
      )}

      {(data || !isLoading) && !error && (
        <fieldset disabled={!canManage} className="min-w-0 space-y-6">
          <div className="rounded-lg border p-6 space-y-6">
            <DayInput
              label="Conversation history (days)"
              description="Deletes ChatEvent records older than this many days. Leave blank to keep forever."
              value={convDays}
              onChange={setConvDays}
            />
            <DayInput
              label="Audit logs (days)"
              description="Deletes audit log entries older than this many days. Subject to a minimum compliance floor."
              value={auditDays}
              onChange={setAuditDays}
            />
            <DayInput
              label="Evaluation scores & snapshots (days)"
              description="Deletes evaluation scores and saved conversation snapshots older than this many days."
              value={evalDays}
              onChange={setEvalDays}
            />
          </div>

          <div className="rounded-lg border p-4 flex items-center justify-between">
            <div>
              <p className="text-sm font-medium">Enable automatic deletion</p>
              <p className="text-xs text-muted-foreground">
                The retention worker runs daily. Disable to pause all deletions without losing your
                configuration.
              </p>
            </div>
            {enabled ? (
              <Switch
                checked={enabled}
                onCheckedChange={(v) => {
                  setEnabled(v)
                  mutation.mutate(buildUpdate(v))
                }}
              />
            ) : (
              <AlertDialog>
                <AlertDialogTrigger asChild>
                  <Switch checked={false} />
                </AlertDialogTrigger>
                <AlertDialogContent>
                  <AlertDialogHeader>
                    <AlertDialogTitle>Enable automatic deletion?</AlertDialogTitle>
                    <AlertDialogDescription>
                      This will permanently delete data older than the configured thresholds every
                      day. This action cannot be undone. Make sure your day counts are correct
                      before proceeding.
                    </AlertDialogDescription>
                  </AlertDialogHeader>
                  <AlertDialogFooter>
                    <AlertDialogCancel>Cancel</AlertDialogCancel>
                    <AlertDialogAction
                      className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
                      onClick={handleEnable}
                    >
                      Enable deletion
                    </AlertDialogAction>
                  </AlertDialogFooter>
                </AlertDialogContent>
              </AlertDialog>
            )}
          </div>

          {canManage && <div className="flex items-center gap-3">
            <Button onClick={handleSave} disabled={mutation.isPending}>
              {mutation.isPending ? "Saving…" : "Save policy"}
            </Button>
            {mutation.isSuccess && (
              <span className="text-sm text-muted-foreground">Saved.</span>
            )}
            {mutation.isError && (
              <span className="text-sm text-destructive">
                Failed to save.{" "}
                {(mutation.error as { response?: { data?: { detail?: string } } })?.response?.data
                  ?.detail ?? "Check your values and try again."}
              </span>
            )}
          </div>}
        </fieldset>
      )}
    </div>
  )
}
