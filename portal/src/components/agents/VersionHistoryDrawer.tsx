"use client"

import { useState } from "react"
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query"
import { History, RotateCcw, ChevronDown, ChevronRight } from "lucide-react"
import Link from "next/link"
import { agentVersionsApi } from "@/lib/api/agents"
import { checkIdFromNote } from "@/lib/checks"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog"
import type { AgentVersion } from "@/lib/types/agent"

interface Props {
  agentId: string
}

function formatDate(iso: string) {
  return new Date(iso).toLocaleString()
}

function DiffField({ label, a, b }: { label: string; a: any; b: any }) {
  const aStr = JSON.stringify(a, null, 2) ?? "—"
  const bStr = JSON.stringify(b, null, 2) ?? "—"
  if (aStr === bStr) return null
  return (
    <div className="mb-3">
      <p className="text-xs font-medium text-muted-foreground mb-1 uppercase tracking-wide">{label}</p>
      <div className="grid grid-cols-2 gap-2 text-xs">
        <pre className="bg-red-50 dark:bg-red-950/30 border border-red-200 dark:border-red-900 rounded p-2 overflow-auto whitespace-pre-wrap">{aStr}</pre>
        <pre className="bg-green-50 dark:bg-green-950/30 border border-green-200 dark:border-green-900 rounded p-2 overflow-auto whitespace-pre-wrap">{bStr}</pre>
      </div>
    </div>
  )
}

function VersionDiff({ base, target }: { base: AgentVersion; target: AgentVersion }) {
  const bc = base.config
  const tc = target.config
  return (
    <div>
      <div className="flex justify-between text-xs text-muted-foreground mb-3 pb-2 border-b">
        <span>← v{base.version_number} (from)</span>
        <span>v{target.version_number} (to) →</span>
      </div>
      <DiffField label="System message" a={bc.system_message} b={tc.system_message} />
      <DiffField label="Model" a={bc.model_ref_id} b={tc.model_ref_id} />
      <DiffField label="Tools" a={bc.tool_ids} b={tc.tool_ids} />
      <DiffField label="Knowledge bases" a={bc.knowledge_base_ids} b={tc.knowledge_base_ids} />
      <DiffField label="Max iterations" a={bc.max_iterations} b={tc.max_iterations} />
      <DiffField label="Temperature" a={bc.temperature} b={tc.temperature} />
      <DiffField label="Guardrail config" a={bc.guardrail_config} b={tc.guardrail_config} />
      {JSON.stringify(bc) === JSON.stringify(tc) && (
        <p className="text-sm text-muted-foreground text-center py-4">No differences</p>
      )}
    </div>
  )
}

export function VersionHistoryDrawer({ agentId }: Props) {
  const [open, setOpen] = useState(false)
  const [selectedVersion, setSelectedVersion] = useState<AgentVersion | null>(null)
  const [compareMode, setCompareMode] = useState(false)
  const [compareBase, setCompareBase] = useState<AgentVersion | null>(null)
  const [restoreTarget, setRestoreTarget] = useState<AgentVersion | null>(null)
  const [confirmOpen, setConfirmOpen] = useState(false)

  const queryClient = useQueryClient()

  const { data: versions = [], isLoading } = useQuery<AgentVersion[]>({
    queryKey: ["agent-versions", agentId],
    queryFn: () => agentVersionsApi.list(agentId).then((r) => r.data),
    enabled: open,
  })

  const restoreMutation = useMutation({
    mutationFn: (versionNumber: number) =>
      agentVersionsApi.restore(agentId, versionNumber).then((r) => r.data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["agent", agentId] })
      queryClient.invalidateQueries({ queryKey: ["agent-versions", agentId] })
      setConfirmOpen(false)
      setOpen(false)
    },
  })

  function handleRestoreClick(v: AgentVersion) {
    setRestoreTarget(v)
    setConfirmOpen(true)
  }

  return (
    <>
      <Button variant="outline" size="sm" onClick={() => setOpen(true)}>
        <History className="w-4 h-4 mr-1" />
        Version history
      </Button>

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-4xl max-h-[85vh] flex flex-col overflow-hidden">
          <DialogHeader>
            <DialogTitle>Version history</DialogTitle>
          </DialogHeader>

          <div className="flex flex-1 gap-4 overflow-hidden min-h-0">
            {/* Version list */}
            <div className="w-64 flex-shrink-0 overflow-y-auto border-r pr-3">
              {isLoading && <p className="text-sm text-muted-foreground">Loading…</p>}
              {!isLoading && versions.length === 0 && (
                <p className="text-sm text-muted-foreground">No versions yet.</p>
              )}
              {versions.map((v) => (
                <div
                  key={v.id}
                  className={`p-2 rounded cursor-pointer mb-1 border text-sm ${
                    selectedVersion?.id === v.id
                      ? "border-primary bg-primary/5"
                      : "border-transparent hover:bg-muted"
                  }`}
                  onClick={() => {
                    setSelectedVersion(v)
                    setCompareMode(false)
                    setCompareBase(null)
                  }}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-medium">v{v.version_number}</span>
                    {selectedVersion?.id === v.id ? (
                      <ChevronDown className="w-3 h-3" />
                    ) : (
                      <ChevronRight className="w-3 h-3" />
                    )}
                  </div>
                  <p className="text-xs text-muted-foreground">{formatDate(v.created_at)}</p>
                  {v.note && <p className="text-xs italic text-muted-foreground truncate">{v.note}</p>}
                </div>
              ))}
            </div>

            {/* Detail / diff panel */}
            <div className="flex-1 overflow-y-auto">
              {!selectedVersion && (
                <p className="text-sm text-muted-foreground">Select a version to inspect.</p>
              )}

              {selectedVersion && !compareMode && (
                <div>
                  <div className="flex items-center justify-between mb-3">
                    <h3 className="font-medium">v{selectedVersion.version_number}</h3>
                    <div className="flex gap-2">
                      {versions.length > 1 && (
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => {
                            setCompareMode(true)
                            setCompareBase(selectedVersion)
                          }}
                        >
                          Compare…
                        </Button>
                      )}
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => handleRestoreClick(selectedVersion)}
                      >
                        <RotateCcw className="w-3 h-3 mr-1" />
                        Restore
                      </Button>
                    </div>
                  </div>
                  <p className="text-xs text-muted-foreground mb-3">{formatDate(selectedVersion.created_at)}</p>
                  {selectedVersion.note && (
                    <p className="text-xs italic text-muted-foreground mb-3">{selectedVersion.note}</p>
                  )}
                  {checkIdFromNote(selectedVersion.note) && (
                    <Link
                      href={`/evaluation/checks/${checkIdFromNote(selectedVersion.note)}`}
                      className="text-xs underline mb-3 inline-block"
                    >
                      View the check this version shipped with
                    </Link>
                  )}
                  <pre className="text-xs bg-muted rounded p-3 overflow-auto whitespace-pre-wrap">
                    {JSON.stringify(selectedVersion.config, null, 2)}
                  </pre>
                </div>
              )}

              {compareMode && compareBase && (
                <div>
                  <div className="flex items-center justify-between mb-3">
                    <h3 className="font-medium">Compare v{compareBase.version_number} with…</h3>
                    <Button variant="outline" size="sm" onClick={() => setCompareMode(false)}>
                      Cancel
                    </Button>
                  </div>
                  <div className="flex flex-wrap gap-1 mb-4">
                    {versions
                      .filter((v) => v.id !== compareBase.id)
                      .map((v) => (
                        <button
                          key={v.id}
                          className="px-2 py-1 text-xs rounded border hover:bg-muted"
                          onClick={() => {
                            setSelectedVersion(v)
                            setCompareMode(false)
                            setCompareBase(null)
                            // show diff: use compareBase as "from", v as "to"
                            setSelectedVersion(null)
                            setCompareBase(compareBase)
                            // render diff inline
                            setCompareMode(true)
                            setSelectedVersion(v)
                          }}
                        >
                          v{v.version_number}
                        </button>
                      ))}
                  </div>
                  {selectedVersion && selectedVersion.id !== compareBase.id && (
                    <VersionDiff base={compareBase} target={selectedVersion} />
                  )}
                </div>
              )}
            </div>
          </div>
        </DialogContent>
      </Dialog>

      {/* Restore confirm */}
      <Dialog open={confirmOpen} onOpenChange={setConfirmOpen}>
        <DialogContent className="max-w-sm">
          <DialogHeader>
            <DialogTitle>Restore v{restoreTarget?.version_number}?</DialogTitle>
          </DialogHeader>
          <p className="text-sm text-muted-foreground">
            The current config will be saved as a new version before the restore is applied. This
            action can be undone by restoring the version that was created automatically.
          </p>
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirmOpen(false)}>
              Cancel
            </Button>
            <Button
              onClick={() => restoreTarget && restoreMutation.mutate(restoreTarget.version_number)}
              disabled={restoreMutation.isPending}
            >
              {restoreMutation.isPending ? "Restoring…" : "Restore"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
