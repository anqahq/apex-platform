"use client"

import * as React from "react"
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ResponsiveContainer,
} from "recharts"
import type { ScoreTrendPoint } from "@/lib/types/evaluation"

const COLORS = ["#6366f1", "#f59e0b", "#10b981", "#ef4444", "#8b5cf6"]

interface Props {
  dataPoints: ScoreTrendPoint[]
}

function formatDate(d: string) {
  try {
    return new Date(d + "T00:00:00").toLocaleDateString(undefined, {
      month: "short",
      day: "numeric",
    })
  } catch {
    return d
  }
}

export function ScoreTrendsChart({ dataPoints }: Props) {
  if (dataPoints.length === 0) {
    return (
      <div className="flex items-center justify-center h-48 text-muted-foreground text-sm">
        No completed evaluation runs in this period.
      </div>
    )
  }

  // Unique agents (preserving insertion order by date)
  const agentMap = new Map<string, string>()
  for (const p of dataPoints) {
    const id = p.agent_id ?? "none"
    if (!agentMap.has(id)) agentMap.set(id, p.agent_name ?? "No agent")
  }
  const agents = Array.from(agentMap.entries()).map(([id, name]) => ({ id, name }))

  // Pivot: {date -> {agentName: avg_score}}
  const byDate = new Map<string, Record<string, unknown>>()
  for (const p of dataPoints) {
    const id = p.agent_id ?? "none"
    const name = agentMap.get(id) ?? "No agent"
    if (!byDate.has(p.date)) byDate.set(p.date, { date: p.date })
    byDate.get(p.date)![name] = p.avg_score
  }

  const chartData = Array.from(byDate.values()).sort((a, b) =>
    (a.date as string).localeCompare(b.date as string)
  )

  return (
    <ResponsiveContainer width="100%" height={300}>
      <LineChart data={chartData} margin={{ top: 5, right: 20, left: 0, bottom: 5 }}>
        <CartesianGrid strokeDasharray="3 3" className="stroke-muted" />
        <XAxis dataKey="date" tickFormatter={formatDate} tick={{ fontSize: 12 }} />
        <YAxis domain={[0, 5]} ticks={[0, 1, 2, 3, 4, 5]} tick={{ fontSize: 12 }} width={28} />
        <Tooltip
          labelFormatter={formatDate}
          formatter={(value: number, name: string) => [value.toFixed(2), name]}
        />
        <Legend />
        {agents.map(({ id, name }, i) => (
          <Line
            key={id}
            type="monotone"
            dataKey={name}
            stroke={COLORS[i % COLORS.length]}
            strokeWidth={2}
            dot={{ r: 3 }}
            connectNulls
          />
        ))}
      </LineChart>
    </ResponsiveContainer>
  )
}
