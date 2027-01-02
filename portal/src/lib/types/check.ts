export interface CheckItem {
  saved_conversation_id: string
  label: string
  baseline_avg_score: number | null
  new_avg_score: number | null
  delta: number | null
  baseline_answer: string | null
  new_answer: string | null
  regressed: boolean
  errored: boolean
  error: string | null
}

export interface CheckReport {
  id: string
  suite_id: string
  target: string
  target_run_id: string
  baseline_run_id: string
  status: "running" | "completed" | "failed" | string
  passed: boolean | null
  baseline_overall: number | null
  new_overall: number | null
  delta: number | null
  reasons: string[]
  error: string | null
  items: CheckItem[]
  regressed_items: CheckItem[]
  errored_items: CheckItem[]
}
