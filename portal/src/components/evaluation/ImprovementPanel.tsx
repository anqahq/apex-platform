"use client"

import { useState } from "react"
import Link from "next/link"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Loader2, Sparkles } from "lucide-react"
import { agentsApi } from "@/lib/api/agents"
import {
  agentDraftsApi,
  draftFromAgent,
  fetchAgentDraft,
  improvementsApi,
  type ImprovementResponse,
} from "@/lib/api/improvements"
import { diffLines, type DiffKind } from "@/lib/utils/lineDiff"
import type { WeakSpotCluster } from "@/lib/types/evaluation"
import { Button } from "@/components/ui/button"
import { Textarea } from "@/components/ui/textarea"

const DIFF_STYLE: Record<DiffKind, string> = {
  same: "text-muted-foreground",
  add: "bg-green-100 text-green-900 dark:bg-green-900/30 dark:text-green-300",
  remove: "bg-red-100 text-red-900 dark:bg-red-900/30 dark:text-red-300",
}
const DIFF_MARK: Record<DiffKind, string> = { same: " ", add: "+", remove: "-" }

function InstructionsDiff({ live, draft }: { live: string; draft: string }) {
  return (
    <pre className="max-h-72 overflow-auto rounded-md border bg-muted/30 p-2 text-xs leading-relaxed">
      {diffLines(live, draft).map((line, i) => (
        <div key={i} className={`whitespace-pre-wrap ${DIFF_STYLE[line.kind]}`}>
          {DIFF_MARK[line.kind]} {line.text}
        </div>
      ))}
    </pre>
  )
}

function Suggestion({
  agentId,
  result,
}: {
  agentId: string
  result: ImprovementResponse
}) {
  const queryClient = useQueryClient()
  const { data: agent } = useQuery({
    queryKey: ["agent", agentId],
    queryFn: () => agentsApi.get(agentId).then((r) => r.data),
  })
  const { data: savedDraft } = useQuery({
    queryKey: ["agent-draft", agentId],
    queryFn: () => fetchAgentDraft(agentId),
  })
  const [edited, setEdited] = useState<string | null>(null)
  const current = edited ?? savedDraft?.system_message ?? result.instructions ?? ""

  const save = useMutation({
    mutationFn: () => {
      if (!agent) throw new Error("agent not loaded")
      const base = savedDraft ?? draftFromAgent(agent, current)
      return agentDraftsApi.put(agentId, { ...base, system_message: current })
    },
    onSuccess: () => {
      setEdited(null)
      void queryClient.invalidateQueries({ queryKey: ["agent-draft", agentId] })
    },
  })

  const hasPrompt = result.kind !== "knowledge" && result.instructions !== null
  const hasKnowledge = result.kind !== "prompt" && result.missing_topics.length > 0
  const dirty = edited !== null || (!result.draft_saved && !save.isSuccess)

  return (
    <div className="space-y-4 rounded-md border p-3 text-sm">
      <div className="space-y-1">
        <p className="font-medium">Diagnosis</p>
        <p className="text-muted-foreground">{result.diagnosis}</p>
        <p className="text-xs text-muted-foreground">{result.rationale}</p>
      </div>

      {hasPrompt && (
        <div className="space-y-2">
          <p className="font-medium">Instructions: live vs draft</p>
          {result.based_on_draft && (
            <p className="text-xs text-muted-foreground">
              This agent already had an unshipped draft; the suggestion rewrites the draft, not the
              live instructions.
            </p>
          )}
          <InstructionsDiff live={agent?.system_message ?? ""} draft={current} />
          <p className="text-xs text-muted-foreground">Edit the draft</p>
          <Textarea
            rows={8}
            value={current}
            onChange={(e) => setEdited(e.target.value)}
            aria-label="Draft instructions"
          />
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              onClick={() => save.mutate()}
              disabled={!dirty || save.isPending || !agent}
            >
              {save.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : "Save as draft"}
            </Button>
            {!dirty && <span className="text-xs text-muted-foreground">Draft saved</span>}
            {save.isError && (
              <span className="text-xs text-destructive">Could not save the draft.</span>
            )}
          </div>
        </div>
      )}

      {hasKnowledge && (
        <div className="space-y-1">
          <p className="font-medium">Missing topics</p>
          <ul className="list-disc pl-5 text-muted-foreground">
            {result.missing_topics.map((topic) => (
              <li key={topic}>{topic}</li>
            ))}
          </ul>
          <Link href="/knowledge" className="text-xs text-primary hover:underline">
            Add documents in the knowledge base
          </Link>
        </div>
      )}

      {result.check_id && (
        <div className="space-y-1">
          <p className="font-medium">Test</p>
          <p className="text-xs text-muted-foreground">
            The draft is being checked against the conversations of this weak spot.
          </p>
          <Link
            href={`/evaluation/checks/${result.check_id}`}
            className="text-xs text-primary hover:underline"
          >
            Open the check
          </Link>
        </div>
      )}
    </div>
  )
}

export function ImprovementPanel({
  agentId,
  cluster,
}: {
  agentId: string
  cluster: WeakSpotCluster
}) {
  const suggest = useMutation({
    mutationFn: () =>
      improvementsApi
        .suggest({
          agent_id: agentId,
          score_ids: cluster.items.slice(0, 20).map((i) => i.score_id),
          theme: cluster.theme.slice(0, 120),
        })
        .then((r) => r.data),
  })

  return (
    <div className="space-y-3 pt-2">
      {!suggest.data && (
        <Button size="sm" variant="outline" onClick={() => suggest.mutate()} disabled={suggest.isPending}>
          {suggest.isPending ? (
            <>
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />
              Writing a suggestion...
            </>
          ) : (
            <>
              <Sparkles className="mr-2 h-4 w-4" />
              Suggest a fix
            </>
          )}
        </Button>
      )}
      {suggest.isError && (
        <p className="text-xs text-destructive">Could not suggest a fix. Please try again.</p>
      )}
      {suggest.data && <Suggestion agentId={agentId} result={suggest.data} />}
    </div>
  )
}
