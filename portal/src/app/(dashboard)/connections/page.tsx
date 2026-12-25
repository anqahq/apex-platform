"use client"

import { useEffect, useState } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { Plug, Loader2, Trash2, Pencil, KeyRound, FlaskConical } from "lucide-react"

import { apiErrorMessage, connectionsApi } from "@/lib/api/connections"
import type { Connection, ConnectionTestResult } from "@/lib/types/model"
import { usePermissions } from "@/lib/hooks/usePermissions"
import { useAuth } from "@/lib/hooks/useAuth"
import { relativeTime } from "@/lib/utils/relativeTime"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { ConnectionForm, type ConnectionFormMode } from "@/components/connections/ConnectionForm"
import { providerLabel } from "@/components/connections/providers"

interface DeleteConflict {
  id: string
  message: string
}

export default function ConnectionsPage() {
  const queryClient = useQueryClient()
  const { hasPermission } = usePermissions()
  const { user } = useAuth()
  const canManage = hasPermission("connections:manage")

  const [panel, setPanel] = useState<{ id: string; mode: Exclude<ConnectionFormMode, "create"> } | null>(null)
  const [conflict, setConflict] = useState<DeleteConflict | null>(null)
  const [deletingId, setDeletingId] = useState<string | null>(null)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [testingId, setTestingId] = useState<string | null>(null)
  const [testResults, setTestResults] = useState<Record<string, ConnectionTestResult>>({})

  const { data: connections, isLoading } = useQuery({
    queryKey: ["connections"],
    queryFn: async () => {
      const res = await connectionsApi.list()
      return res.data as Connection[]
    },
  })

  useEffect(() => {
    if (!canManage || typeof window === "undefined") return
    const id = new URLSearchParams(window.location.search).get("replace")
    if (id) setPanel({ id, mode: "replace_key" })
  }, [canManage])

  const remove = async (id: string, force: boolean) => {
    setDeletingId(id)
    setDeleteError(null)
    try {
      await connectionsApi.delete(id, force)
      setConflict(null)
      queryClient.invalidateQueries({ queryKey: ["connections"] })
      queryClient.invalidateQueries({ queryKey: ["model-refs"] })
    } catch (e) {
      const status = (e as { response?: { status?: number } })?.response?.status
      const message = apiErrorMessage(e, "Could not delete the connection")
      if (status === 409 && !force) setConflict({ id, message })
      else {
        setConflict(null)
        setDeleteError(message)
      }
    } finally {
      setDeletingId(null)
    }
  }

  const runTest = async (id: string) => {
    setTestingId(id)
    try {
      const res = await connectionsApi.testSaved(id)
      setTestResults((r) => ({ ...r, [id]: res.data }))
    } catch (e) {
      setTestResults((r) => ({ ...r, [id]: { ok: false, error: apiErrorMessage(e, "Test failed") } }))
    } finally {
      setTestingId(null)
    }
  }

  const updatedBy = (c: Connection) => {
    if (!c.key_updated_by) return null
    return c.key_updated_by === user?.id ? "you" : "a teammate"
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Plug className="h-6 w-6 text-primary" />
        <div>
          <h1 className="text-3xl font-bold">Connections</h1>
          <p className="text-muted-foreground">Provider accounts your models run on</p>
        </div>
      </div>

      {canManage && (
        <Card className="max-w-3xl">
          <CardHeader>
            <CardTitle>New connection</CardTitle>
            <CardDescription>Pick a provider and paste its API key</CardDescription>
          </CardHeader>
          <CardContent>
            <ConnectionForm mode="create" />
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Existing connections</CardTitle>
          <CardDescription>
            Used by models and agents{canManage ? "" : " (read-only: you need the connections:manage permission to change them)"}
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {deleteError && (
            <div role="alert" className="rounded-md border border-destructive/40 p-3 text-sm text-destructive">
              {deleteError}
            </div>
          )}
          {isLoading && (
            <div className="flex items-center gap-2 text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" />
              Loading...
            </div>
          )}
          {!isLoading && (!connections || connections.length === 0) && (
            <p className="text-sm text-muted-foreground">No connections yet.</p>
          )}
          {connections?.map((c) => {
            const rejected = c.key_status === "rejected"
            const result = testResults[c.id]
            const busy = deletingId === c.id
            return (
              <div key={c.id} className="space-y-3 rounded-md border p-3">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <span className="font-medium">{c.name}</span>
                      {rejected && <Badge variant="destructive">Key rejected</Badge>}
                    </div>
                    <div className="text-sm text-muted-foreground">
                      {providerLabel(c)}
                      {c.base_url ? ` • ${c.base_url}` : ""}
                    </div>
                    <div className="text-xs text-muted-foreground">
                      {c.api_key_last4 ? (
                        <>
                          Key …{c.api_key_last4}
                          {c.key_updated_at
                            ? ` • updated ${relativeTime(c.key_updated_at)}${updatedBy(c) ? ` by ${updatedBy(c)}` : ""}`
                            : ""}
                        </>
                      ) : c.auth_type?.toLowerCase() === "env" ? (
                        `Key from server env var ${c.api_key_env_var || "(provider default)"}`
                      ) : (
                        "No API key"
                      )}
                      {" • "}added {relativeTime(c.created_at)} • last used {relativeTime(c.last_used_at)}
                    </div>
                  </div>
                  {canManage && (
                    <div className="flex items-center gap-1">
                      <Button
                        variant={rejected ? "default" : "outline"}
                        size="sm"
                        onClick={() => setPanel({ id: c.id, mode: "replace_key" })}
                      >
                        <KeyRound className="mr-1 h-4 w-4" />
                        Replace key
                      </Button>
                      <Button variant="outline" size="sm" onClick={() => runTest(c.id)} disabled={testingId === c.id}>
                        {testingId === c.id ? (
                          <Loader2 className="mr-1 h-4 w-4 animate-spin" />
                        ) : (
                          <FlaskConical className="mr-1 h-4 w-4" />
                        )}
                        Test
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon"
                        onClick={() => setPanel({ id: c.id, mode: "edit" })}
                        aria-label="Edit connection"
                      >
                        <Pencil className="h-4 w-4" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon"
                        onClick={() => remove(c.id, false)}
                        disabled={busy}
                        aria-label="Delete connection"
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </div>
                  )}
                </div>

                {result && (
                  <p className={result.ok ? "text-sm text-green-700 dark:text-green-400" : "text-sm text-destructive"}>
                    {result.ok
                      ? `Connected — ${result.model_count ?? 0} models available`
                      : result.error || "Connection failed"}
                  </p>
                )}

                {canManage && conflict?.id === c.id && (
                  <div role="alertdialog" className="space-y-2 rounded-md border border-destructive/40 p-3 text-sm">
                    <p>{conflict.message}</p>
                    <div className="flex justify-end gap-2">
                      <Button variant="outline" size="sm" onClick={() => setConflict(null)}>
                        Cancel
                      </Button>
                      <Button variant="destructive" size="sm" onClick={() => remove(c.id, true)} disabled={busy}>
                        Delete anyway
                      </Button>
                    </div>
                  </div>
                )}

                {canManage && panel?.id === c.id && (
                  <div className="rounded-md border border-primary/40 p-3">
                    <div className="mb-3 text-sm font-medium">
                      {panel.mode === "replace_key" ? "Replace key" : "Edit connection"}
                    </div>
                    <ConnectionForm
                      key={`${c.id}-${panel.mode}`}
                      mode={panel.mode}
                      connection={c}
                      onSaved={() => setPanel(null)}
                      onCancel={() => setPanel(null)}
                    />
                  </div>
                )}
              </div>
            )
          })}
        </CardContent>
      </Card>
    </div>
  )
}
