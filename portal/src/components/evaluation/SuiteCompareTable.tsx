"use client"

import * as React from "react"
import { useQuery } from "@tanstack/react-query"
import { Loader2, TrendingUp, TrendingDown, Minus } from "lucide-react"
import { evaluationApi } from "@/lib/api/evaluation"

interface Props {
  suiteId: string
  newRunId: string
  baselineRunId: string
}

function DeltaBadge({ delta }: { delta: number | null }) {
  if (delta == null) return <span className="text-muted-foreground text-xs">—</span>
  if (Math.abs(delta) < 0.05)
    return (
      <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
        <Minus className="h-3 w-3" />
        {delta.toFixed(2)}
      </span>
    )
  if (delta > 0)
    return (
      <span className="inline-flex items-center gap-1 text-xs font-medium text-green-600 dark:text-green-400">
        <TrendingUp className="h-3 w-3" />+{delta.toFixed(2)}
      </span>
    )
  return (
    <span className="inline-flex items-center gap-1 text-xs font-medium text-red-600 dark:text-red-400">
      <TrendingDown className="h-3 w-3" />
      {delta.toFixed(2)}
    </span>
  )
}

export function SuiteCompareTable({ suiteId, newRunId, baselineRunId }: Props) {
  const { data, isLoading, error } = useQuery({
    queryKey: ["suite-compare", suiteId, newRunId, baselineRunId],
    queryFn: async () => {
      const res = await evaluationApi.compareSuiteRuns(suiteId, newRunId, baselineRunId)
      return res.data
    },
  })

  if (isLoading)
    return (
      <div className="flex justify-center py-8">
        <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
      </div>
    )

  if (error || !data)
    return <p className="text-sm text-destructive">Failed to load comparison.</p>

  return (
    <div className="space-y-4">
      <div className="flex gap-6 text-sm">
        <div>
          <span className="text-muted-foreground">Baseline avg </span>
          <span className="font-medium">{data.baseline_overall?.toFixed(2) ?? "—"}</span>
        </div>
        <div>
          <span className="text-muted-foreground">New avg </span>
          <span className="font-medium">{data.new_overall?.toFixed(2) ?? "—"}</span>
        </div>
        <div>
          <span className="text-muted-foreground">Overall </span>
          <DeltaBadge delta={data.overall_delta} />
        </div>
      </div>

      <div className="overflow-x-auto rounded-md border">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b bg-muted/50">
              <th className="px-4 py-2 text-left font-medium">Conversation</th>
              <th className="px-4 py-2 text-right font-medium">Baseline</th>
              <th className="px-4 py-2 text-right font-medium">New</th>
              <th className="px-4 py-2 text-right font-medium">Delta</th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((item) => (
              <tr key={item.saved_conversation_id} className="border-b last:border-0 hover:bg-muted/30">
                <td className="px-4 py-2 max-w-[220px] truncate" title={item.label}>
                  {item.label}
                </td>
                <td className="px-4 py-2 text-right tabular-nums">
                  {item.baseline_avg_score?.toFixed(2) ?? <span className="text-muted-foreground">—</span>}
                </td>
                <td className="px-4 py-2 text-right tabular-nums">
                  {item.new_avg_score?.toFixed(2) ?? <span className="text-muted-foreground">—</span>}
                </td>
                <td className="px-4 py-2 text-right">
                  <DeltaBadge delta={item.delta} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
