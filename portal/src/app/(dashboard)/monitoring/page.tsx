"use client"

import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Activity, Clock, MessageSquare, Zap } from "lucide-react"
import { monitoringApi } from "@/lib/api/monitoring"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Button } from "@/components/ui/button"

type Summary = {
  total_requests: number
  total_tokens: number
  total_input_tokens: number
  total_output_tokens: number
  avg_latency_ms: number
  error_count: number
  error_rate: number
}

type DailyUsage = { day: string; requests: number; tokens: number }[]
type ToolStat = { tool_name: string; call_count: number }[]

const DAY_OPTIONS = [7, 14, 30] as const

function StatCard({
  title,
  value,
  sub,
  icon: Icon,
}: {
  title: string
  value: string
  sub?: string
  icon: React.ElementType
}) {
  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between pb-2">
        <CardTitle className="text-sm font-medium text-muted-foreground">{title}</CardTitle>
        <Icon className="h-4 w-4 text-muted-foreground" />
      </CardHeader>
      <CardContent>
        <div className="text-2xl font-bold">{value}</div>
        {sub && <p className="text-xs text-muted-foreground mt-1">{sub}</p>}
      </CardContent>
    </Card>
  )
}

function BarChart({ data }: { data: DailyUsage }) {
  if (!data.length) {
    return <p className="text-sm text-muted-foreground py-8 text-center">No data yet</p>
  }
  const max = Math.max(...data.map((d) => d.requests), 1)
  return (
    <div className="flex items-end gap-1 h-32">
      {data.map((d) => (
        <div key={d.day} className="flex-1 flex flex-col items-center gap-1 min-w-0">
          <div
            className="w-full bg-primary rounded-sm min-h-[2px]"
            style={{ height: `${Math.round((d.requests / max) * 100)}%` }}
            title={`${d.requests} requests`}
          />
          <span className="text-[10px] text-muted-foreground truncate w-full text-center">
            {d.day.slice(5)}
          </span>
        </div>
      ))}
    </div>
  )
}

export default function MonitoringPage() {
  const [days, setDays] = useState<7 | 14 | 30>(7)

  const { data: summary, isLoading: loadingSummary } = useQuery<Summary>({
    queryKey: ["monitoring-summary", days],
    queryFn: () => monitoringApi.getSummary(days).then((r) => r.data),
  })

  const { data: dailyUsage = [], isLoading: loadingDaily } = useQuery<DailyUsage>({
    queryKey: ["monitoring-daily", days],
    queryFn: () => monitoringApi.getDailyUsage(days).then((r) => r.data),
  })

  const { data: toolStats = [], isLoading: loadingTools } = useQuery<ToolStat>({
    queryKey: ["monitoring-tools", days],
    queryFn: () => monitoringApi.getToolStats(days).then((r) => r.data),
  })

  const fmt = (n?: number) => (n == null ? "—" : n.toLocaleString())

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between">
        <div>
          <h1 className="text-3xl font-bold">Monitoring</h1>
          <p className="text-muted-foreground">Performance metrics and usage analytics</p>
        </div>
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

      {/* Summary cards */}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatCard
          title="Total Requests"
          value={loadingSummary ? "…" : fmt(summary?.total_requests)}
          icon={MessageSquare}
        />
        <StatCard
          title="Total Tokens"
          value={loadingSummary ? "…" : fmt(summary?.total_tokens)}
          sub={
            summary
              ? `${fmt(summary.total_input_tokens)} in / ${fmt(summary.total_output_tokens)} out`
              : undefined
          }
          icon={Zap}
        />
        <StatCard
          title="Avg Latency"
          value={loadingSummary ? "…" : summary ? `${fmt(summary.avg_latency_ms)} ms` : "—"}
          icon={Clock}
        />
        <StatCard
          title="Error Rate"
          value={loadingSummary ? "…" : summary ? `${(summary.error_rate * 100).toFixed(1)}%` : "—"}
          sub={summary ? `${fmt(summary.error_count)} errors` : undefined}
          icon={Activity}
        />
      </div>

      {/* Daily requests chart */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Requests per day</CardTitle>
        </CardHeader>
        <CardContent>
          {loadingDaily ? (
            <div className="h-32 flex items-center justify-center text-muted-foreground text-sm">Loading…</div>
          ) : (
            <BarChart data={dailyUsage} />
          )}
        </CardContent>
      </Card>

      {/* Tool usage */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Tool usage</CardTitle>
        </CardHeader>
        <CardContent>
          {loadingTools ? (
            <div className="py-4 text-center text-sm text-muted-foreground">Loading…</div>
          ) : toolStats.length === 0 ? (
            <p className="text-sm text-muted-foreground py-4 text-center">No tool calls recorded yet</p>
          ) : (
            <div className="space-y-3">
              {toolStats.map((t) => {
                const max = toolStats[0]?.call_count || 1
                return (
                  <div key={t.tool_name} className="flex items-center gap-3">
                    <span className="text-sm font-mono w-48 truncate shrink-0">{t.tool_name}</span>
                    <div className="flex-1 bg-muted rounded-full h-2">
                      <div
                        className="bg-primary h-2 rounded-full"
                        style={{ width: `${(t.call_count / max) * 100}%` }}
                      />
                    </div>
                    <span className="text-sm text-muted-foreground w-10 text-right shrink-0">
                      {t.call_count}
                    </span>
                  </div>
                )
              })}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
