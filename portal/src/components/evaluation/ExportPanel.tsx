"use client"

import { useState } from "react"
import { Button } from "@/components/ui/button"
import { Label } from "@/components/ui/label"
import { Input } from "@/components/ui/input"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import { Download, Loader2 } from "lucide-react"
import { fineTuningApi, type ExportRequest } from "@/lib/api/fine-tuning"

export function ExportPanel() {
  const [open, setOpen] = useState(false)
  const [loading, setLoading] = useState(false)
  const [form, setForm] = useState<ExportRequest>({ format: "openai_jsonl" })

  const handleExport = async () => {
    setLoading(true)
    try {
      await fineTuningApi.export(form)
      setOpen(false)
    } finally {
      setLoading(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline">
          <Download className="mr-2 h-4 w-4" />
          Export
        </Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-sm">
        <DialogHeader>
          <DialogTitle>Export fine-tuning data</DialogTitle>
        </DialogHeader>
        <div className="space-y-4 pt-2">
          <div className="space-y-1">
            <Label htmlFor="ft-format">Format</Label>
            <select
              id="ft-format"
              className="flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-sm shadow-sm"
              value={form.format}
              onChange={(e) =>
                setForm((f) => ({ ...f, format: e.target.value as ExportRequest["format"] }))
              }
            >
              <option value="openai_jsonl">OpenAI JSONL</option>
              <option value="anthropic">Anthropic</option>
              <option value="csv">CSV</option>
            </select>
          </div>

          <div className="space-y-1">
            <Label htmlFor="ft-agent">Agent ID (optional)</Label>
            <Input
              id="ft-agent"
              placeholder="uuid"
              value={form.agent_id ?? ""}
              onChange={(e) =>
                setForm((f) => ({ ...f, agent_id: e.target.value || null }))
              }
            />
          </div>

          <div className="grid grid-cols-2 gap-2">
            <div className="space-y-1">
              <Label htmlFor="ft-from">From</Label>
              <Input
                id="ft-from"
                type="date"
                value={form.date_from ?? ""}
                onChange={(e) =>
                  setForm((f) => ({ ...f, date_from: e.target.value || null }))
                }
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="ft-to">To</Label>
              <Input
                id="ft-to"
                type="date"
                value={form.date_to ?? ""}
                onChange={(e) =>
                  setForm((f) => ({ ...f, date_to: e.target.value || null }))
                }
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <div className="space-y-1">
              <Label htmlFor="ft-human">Min human score</Label>
              <Input
                id="ft-human"
                type="number"
                step="0.1"
                min="0"
                max="5"
                placeholder="e.g. 3"
                value={form.min_human_score ?? ""}
                onChange={(e) =>
                  setForm((f) => ({
                    ...f,
                    min_human_score: e.target.value ? Number(e.target.value) : null,
                  }))
                }
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="ft-judge">Min judge score</Label>
              <Input
                id="ft-judge"
                type="number"
                step="0.1"
                min="0"
                max="5"
                placeholder="e.g. 3"
                value={form.min_judge_score ?? ""}
                onChange={(e) =>
                  setForm((f) => ({
                    ...f,
                    min_judge_score: e.target.value ? Number(e.target.value) : null,
                  }))
                }
              />
            </div>
          </div>

          <Button className="w-full" onClick={handleExport} disabled={loading}>
            {loading ? (
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />
            ) : (
              <Download className="mr-2 h-4 w-4" />
            )}
            Download
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
