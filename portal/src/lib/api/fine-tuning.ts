import { apiClient } from "./client"

export interface ExportRequest {
  agent_id?: string | null
  date_from?: string | null
  date_to?: string | null
  min_human_score?: number | null
  min_judge_score?: number | null
  format: "openai_jsonl" | "anthropic" | "csv"
}

export const fineTuningApi = {
  export: async (req: ExportRequest) => {
    const res = await apiClient.post("/evaluation/export", req, { responseType: "blob" })
    const cd: string = res.headers["content-disposition"] || ""
    const match = cd.match(/filename="?([^"]+)"?/)
    const ext = req.format === "csv" ? "csv" : "jsonl"
    const filename = match?.[1] ?? `fine-tuning-export.${ext}`
    const url = window.URL.createObjectURL(res.data as Blob)
    const a = document.createElement("a")
    a.href = url
    a.download = filename
    a.click()
    window.URL.revokeObjectURL(url)
  },
}
