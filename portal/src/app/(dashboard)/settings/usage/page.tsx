"use client"

import { useState } from "react"
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query"
import { BarChart3 } from "lucide-react"
import { quotaApi, type QuotaUpdate } from "@/lib/api/quota"
import { useAuthStore } from "@/lib/store/authStore"
import { usePermissions } from "@/lib/hooks/usePermissions"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

function UsageBar({
  label,
  used,
  limit,
  alertPct,
}: {
  label: string
  used: number
  limit: number | null
  alertPct: number
}) {
  if (limit === null) {
    return (
      <div className="space-y-1">
        <div className="flex justify-between text-sm">
          <span className="font-medium">{label}</span>
          <span className="text-muted-foreground">{used.toLocaleString()} / unlimited</span>
        </div>
        <div className="h-3 rounded-full bg-muted" />
      </div>
    )
  }

  const pct = Math.min(100, (used / limit) * 100)
  const atAlert = pct >= alertPct
  const atLimit = pct >= 100

  return (
    <div className="space-y-1">
      <div className="flex justify-between text-sm">
        <span className="font-medium">{label}</span>
        <span className={atLimit ? "text-destructive font-medium" : "text-muted-foreground"}>
          {used.toLocaleString()} / {limit.toLocaleString()}
        </span>
      </div>
      <div className="relative h-3 rounded-full bg-muted overflow-hidden">
        {/* alert threshold marker */}
        <div
          className="absolute top-0 bottom-0 w-px bg-yellow-400 z-10"
          style={{ left: `${alertPct}%` }}
        />
        <div
          className={`h-full rounded-full transition-all ${
            atLimit ? "bg-destructive" : atAlert ? "bg-yellow-500" : "bg-primary"
          }`}
          style={{ width: `${pct}%` }}
        />
      </div>
      <div className="flex justify-between text-xs text-muted-foreground">
        <span>{pct.toFixed(1)}% used</span>
        <span>alert at {alertPct}%</span>
      </div>
    </div>
  )
}

function LimitEditor({ orgId, current }: { orgId: string; current: { monthly_token_limit: number | null; monthly_request_limit: number | null; alert_threshold_pct: number } }) {
  const qc = useQueryClient()
  const [tokenLimit, setTokenLimit] = useState(current.monthly_token_limit?.toString() ?? "")
  const [requestLimit, setRequestLimit] = useState(current.monthly_request_limit?.toString() ?? "")
  const [alertPct, setAlertPct] = useState(current.alert_threshold_pct.toString())

  const mutation = useMutation({
    mutationFn: (data: QuotaUpdate) => quotaApi.setLimits(orgId, data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["org-quota"] }),
  })

  function handleSave() {
    mutation.mutate({
      monthly_token_limit: tokenLimit ? parseInt(tokenLimit, 10) : null,
      monthly_request_limit: requestLimit ? parseInt(requestLimit, 10) : null,
      alert_threshold_pct: parseInt(alertPct, 10) || 80,
    })
  }

  return (
    <div className="rounded-lg border p-4 space-y-4">
      <h3 className="font-semibold text-sm">Edit Limits</h3>
      <div className="grid grid-cols-3 gap-3">
        <div className="space-y-1">
          <label className="text-xs text-muted-foreground">Monthly token limit</label>
          <Input
            type="number"
            placeholder="Unlimited"
            value={tokenLimit}
            onChange={(e) => setTokenLimit(e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <label className="text-xs text-muted-foreground">Monthly request limit</label>
          <Input
            type="number"
            placeholder="Unlimited"
            value={requestLimit}
            onChange={(e) => setRequestLimit(e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <label className="text-xs text-muted-foreground">Alert threshold %</label>
          <Input
            type="number"
            min={1}
            max={100}
            value={alertPct}
            onChange={(e) => setAlertPct(e.target.value)}
          />
        </div>
      </div>
      <Button size="sm" onClick={handleSave} disabled={mutation.isPending}>
        {mutation.isPending ? "Saving…" : "Save limits"}
      </Button>
      {mutation.isError && (
        <p className="text-xs text-destructive">Failed to save limits.</p>
      )}
    </div>
  )
}

export default function UsagePage() {
  const user = useAuthStore((s) => s.user)
  const isAdmin = usePermissions().hasPermission("org:manage")

  const { data, isLoading, error } = useQuery({
    queryKey: ["org-quota"],
    queryFn: () => quotaApi.getUsage().then((r) => r.data),
  })

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <BarChart3 className="h-6 w-6 text-primary" />
        <div>
          <h1 className="text-3xl font-bold">Usage</h1>
          <p className="text-muted-foreground">Monthly token and request consumption</p>
        </div>
      </div>

      {isLoading && (
        <div className="text-muted-foreground text-sm py-8 text-center">Loading…</div>
      )}

      {error && (
        <div className="text-destructive text-sm py-4">
          Failed to load usage. Check that you have access.
        </div>
      )}

      {data && (
        <div className="space-y-6">
          <div className="rounded-lg border p-4 space-y-6">
            <div className="flex items-center justify-between text-xs text-muted-foreground">
              <span>Period: {data.period}</span>
              <span>Resets {new Date(data.reset_at).toLocaleDateString()}</span>
            </div>
            <UsageBar
              label="Tokens"
              used={data.tokens_used}
              limit={data.monthly_token_limit}
              alertPct={data.alert_threshold_pct}
            />
            <UsageBar
              label="Requests"
              used={data.requests_used}
              limit={data.monthly_request_limit}
              alertPct={data.alert_threshold_pct}
            />
          </div>

          {isAdmin && user?.currentOrgId && (
            <LimitEditor
              orgId={user.currentOrgId}
              current={{
                monthly_token_limit: data.monthly_token_limit,
                monthly_request_limit: data.monthly_request_limit,
                alert_threshold_pct: data.alert_threshold_pct,
              }}
            />
          )}
        </div>
      )}
    </div>
  )
}
