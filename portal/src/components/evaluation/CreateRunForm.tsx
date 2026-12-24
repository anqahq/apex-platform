"use client"

import * as React from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useRouter } from "next/navigation"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { evaluationApi } from "@/lib/api/evaluation"
import type { SavedConversation, JudgeConfig } from "@/lib/types/evaluation"

function formatDate(iso: string) {
  try {
    return new Date(iso).toLocaleString(undefined, {
      dateStyle: "short",
      timeStyle: "short",
    })
  } catch {
    return iso
  }
}

interface CreateRunFormProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  onSuccess?: (runId: string) => void
  preselectedConversationId?: string | null
}

export function CreateRunForm({
  open,
  onOpenChange,
  onSuccess,
  preselectedConversationId,
}: CreateRunFormProps) {
  const router = useRouter()
  const queryClient = useQueryClient()
  const [runName, setRunName] = React.useState("")
  const [savedConversationId, setSavedConversationId] = React.useState("")
  const [evaluateMode, setEvaluateMode] = React.useState<"single" | "conversation" | "batch">("single")

  React.useEffect(() => {
    if (open && preselectedConversationId) {
      setSavedConversationId(preselectedConversationId)
      setEvaluateMode("conversation")
    }
  }, [open, preselectedConversationId])
  const [turnIndex, setTurnIndex] = React.useState(0)
  const [batchIds, setBatchIds] = React.useState<Set<string>>(new Set())
  const [judgeConfigId, setJudgeConfigId] = React.useState("")
  const [submitting, setSubmitting] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)

  const { data: savedData, isLoading: loadingSaved } = useQuery({
    queryKey: ["saved-conversations", open],
    queryFn: async () => {
      const res = await evaluationApi.listSavedConversations({ limit: 100 })
      return res.data
    },
    enabled: open,
  })

  const { data: judgeData, isLoading: loadingJudges } = useQuery({
    queryKey: ["judge-configs", open],
    queryFn: async () => {
      const res = await evaluationApi.listJudgeConfigs({ limit: 100 })
      return res.data
    },
    enabled: open,
  })

  const savedConversations = savedData?.items ?? []
  const judgeConfigs = judgeData?.items ?? []

  const selectedConversation = savedConversations.find(
    (c: SavedConversation) => c.id === savedConversationId
  )

  const toggleBatchId = (id: string) => {
    setBatchIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const canSubmit =
    judgeConfigId &&
    !submitting &&
    (evaluateMode === "batch" ? batchIds.size >= 2 : !!selectedConversation)

  const handleSubmit = async () => {
    if (!judgeConfigId) return
    if (evaluateMode !== "batch" && !selectedConversation) return
    setSubmitting(true)
    setError(null)
    try {
      let scopeType: string
      let scopePayload: Record<string, unknown>

      if (evaluateMode === "batch") {
        scopeType = "batch"
        scopePayload = {
          items: Array.from(batchIds).map((id) => ({ saved_conversation_id: id })),
        }
      } else if (evaluateMode === "conversation") {
        scopeType = "conversation"
        scopePayload = {
          saved_conversation_id: selectedConversation!.id,
          conversation_id: selectedConversation!.conversation_id,
          user_id: selectedConversation!.user_id,
        }
      } else {
        scopeType = "single"
        scopePayload = {
          saved_conversation_id: selectedConversation!.id,
          conversation_id: selectedConversation!.conversation_id,
          user_id: selectedConversation!.user_id,
          turn_index: turnIndex,
        }
      }

      const res = await evaluationApi.createRun({
        name: runName.trim() || undefined,
        scope_type: scopeType,
        scope_payload: scopePayload,
        judge_config_id: judgeConfigId,
      })
      onOpenChange(false)
      const runId = res.data.run_id
      queryClient.invalidateQueries({ queryKey: ["evaluation-runs"] })
      if (onSuccess) {
        onSuccess(runId)
      } else {
        router.push(`/evaluation/${runId}`)
      }
    } catch (e: unknown) {
      const detail =
        (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        (e as Error)?.message ||
        "Failed to create run"
      setError(String(detail))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>Create evaluation run</DialogTitle>
          <DialogDescription>
            Run the judge on one or more saved conversations.
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-4 py-2">
          <div className="grid gap-2">
            <Label htmlFor="run-name">Name <span className="text-muted-foreground font-normal">(optional)</span></Label>
            <Input
              id="run-name"
              value={runName}
              onChange={(e) => setRunName(e.target.value)}
              placeholder="e.g. v2 prompt, after RAG update…"
              disabled={submitting}
            />
          </div>

          <div className="grid gap-2">
            <Label>Mode</Label>
            <div className="flex gap-4 flex-wrap">
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="radio"
                  name="evaluate-mode"
                  checked={evaluateMode === "single"}
                  onChange={() => setEvaluateMode("single")}
                  className="rounded border-input"
                />
                <span className="text-sm">Single turn</span>
              </label>
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="radio"
                  name="evaluate-mode"
                  checked={evaluateMode === "conversation"}
                  onChange={() => setEvaluateMode("conversation")}
                  className="rounded border-input"
                />
                <span className="text-sm">Whole conversation</span>
              </label>
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="radio"
                  name="evaluate-mode"
                  checked={evaluateMode === "batch"}
                  onChange={() => setEvaluateMode("batch")}
                  className="rounded border-input"
                />
                <span className="text-sm">Batch</span>
              </label>
            </div>
          </div>

          {evaluateMode === "batch" ? (
            <div className="grid gap-2">
              <Label>Conversations <span className="text-muted-foreground font-normal">(select 2+)</span></Label>
              {loadingSaved ? (
                <p className="text-xs text-muted-foreground">Loading…</p>
              ) : savedConversations.length === 0 ? (
                <p className="text-xs text-muted-foreground">
                  No saved conversations. Save one from the Test Agent page first.
                </p>
              ) : (
                <div className="max-h-48 overflow-y-auto rounded-md border divide-y">
                  {savedConversations.map((c: SavedConversation) => (
                    <label
                      key={c.id}
                      className="flex items-center gap-3 px-3 py-2 cursor-pointer hover:bg-muted/50"
                    >
                      <input
                        type="checkbox"
                        checked={batchIds.has(c.id)}
                        onChange={() => toggleBatchId(c.id)}
                        disabled={submitting}
                        className="rounded border-input"
                      />
                      <span className="text-sm flex-1 min-w-0 truncate">
                        {c.label}
                        <span className="text-muted-foreground ml-1">
                          ({c.conversation_id.slice(0, 8)}…) · {formatDate(c.created_at)}
                        </span>
                      </span>
                    </label>
                  ))}
                </div>
              )}
              {batchIds.size > 0 && (
                <p className="text-xs text-muted-foreground">
                  {batchIds.size} conversation{batchIds.size !== 1 ? "s" : ""} selected — each evaluated as a whole conversation
                </p>
              )}
            </div>
          ) : (
            <>
              <div className="grid gap-2">
                <Label htmlFor="create-run-conversation">Conversation</Label>
                <select
                  id="create-run-conversation"
                  value={savedConversationId}
                  onChange={(e) => setSavedConversationId(e.target.value)}
                  disabled={loadingSaved}
                  className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
                >
                  <option value="">Select a saved conversation…</option>
                  {savedConversations.map((c: SavedConversation) => (
                    <option key={c.id} value={c.id}>
                      {c.label} ({c.conversation_id.slice(0, 8)}…) · {formatDate(c.created_at)}
                    </option>
                  ))}
                </select>
                {savedConversations.length === 0 && !loadingSaved && (
                  <p className="text-xs text-muted-foreground">
                    No saved conversations. Save one from the Test Agent page first.
                  </p>
                )}
              </div>

              {evaluateMode === "single" && (
                <div className="grid gap-2">
                  <Label htmlFor="create-run-turn">Turn index</Label>
                  <Input
                    id="create-run-turn"
                    type="number"
                    min={0}
                    value={turnIndex}
                    onChange={(e) => setTurnIndex(parseInt(e.target.value, 10) || 0)}
                    disabled={submitting}
                  />
                  <p className="text-xs text-muted-foreground">
                    Which turn to evaluate (0 = first user/assistant pair).
                  </p>
                </div>
              )}
            </>
          )}

          <div className="grid gap-2">
            <Label htmlFor="create-run-judge">Judge config</Label>
            <select
              id="create-run-judge"
              value={judgeConfigId}
              onChange={(e) => setJudgeConfigId(e.target.value)}
              disabled={loadingJudges}
              className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
            >
              <option value="">Select a judge…</option>
              {judgeConfigs.map((j: JudgeConfig) => (
                <option key={j.id} value={j.id}>
                  {j.name}
                </option>
              ))}
            </select>
            {judgeConfigs.length === 0 && !loadingJudges && (
              <p className="text-xs text-muted-foreground">
                No judge configs. Add one in the Judge configs section above.
              </p>
            )}
          </div>

          {error && (
            <p className="text-sm text-destructive">{error}</p>
          )}
        </div>
        <DialogFooter>
          <Button
            variant="outline"
            onClick={() => onOpenChange(false)}
            disabled={submitting}
          >
            Cancel
          </Button>
          <Button
            onClick={() => void handleSubmit()}
            disabled={!canSubmit}
          >
            {submitting
              ? "Creating…"
              : evaluateMode === "batch"
                ? `Create batch run (${batchIds.size})`
                : "Create run"
            }
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
