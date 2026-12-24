"use client"

import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Check, Copy, KeyRound, Loader2, Plus, Trash2 } from "lucide-react"
import { apiKeysApi } from "@/lib/api/api-keys"
import type { ApiKey, ApiKeyCreateResponse } from "@/lib/types/api-key"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"

const VALID_SCOPES = [
  "agents:read",
  "agents:write",
  "knowledge:read",
  "knowledge:write",
  "evaluation:read",
  "evaluation:write",
  "chat:send",
  "monitoring:read",
  "*",
]

function formatDate(iso: string | null): string {
  if (!iso) return "—"
  return new Date(iso).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  })
}

interface FormState {
  name: string
  scopes: string[]
  expires_at: string
}

const EMPTY_FORM: FormState = { name: "", scopes: ["*"], expires_at: "" }

export function ApiKeysCard() {
  const queryClient = useQueryClient()
  const [showForm, setShowForm] = useState(false)
  const [form, setForm] = useState<FormState>(EMPTY_FORM)
  const [formError, setFormError] = useState<string | null>(null)
  const [revealed, setRevealed] = useState<ApiKeyCreateResponse | null>(null)
  const [copied, setCopied] = useState(false)
  const [pendingRevoke, setPendingRevoke] = useState<string | null>(null)

  const { data: keys = [], isLoading } = useQuery({
    queryKey: ["api-keys"],
    queryFn: () => apiKeysApi.list().then((r) => r.data),
  })

  const invalidate = () => queryClient.invalidateQueries({ queryKey: ["api-keys"] })

  const createMutation = useMutation({
    mutationFn: () =>
      apiKeysApi.create({
        name: form.name.trim(),
        scopes: form.scopes,
        expires_at: form.expires_at || null,
      }),
    onSuccess: (res) => {
      invalidate()
      setShowForm(false)
      setForm(EMPTY_FORM)
      setFormError(null)
      setRevealed(res.data)
    },
    onError: (err: any) => {
      setFormError(err?.response?.data?.detail ?? "Failed to create API key.")
    },
  })

  const revokeMutation = useMutation({
    mutationFn: (id: string) => apiKeysApi.revoke(id),
    onSuccess: () => {
      invalidate()
      setPendingRevoke(null)
    },
  })

  const handleCopy = () => {
    if (!revealed) return
    navigator.clipboard.writeText(revealed.plaintext_key)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  const toggleScope = (scope: string) => {
    setForm((prev) => {
      if (scope === "*") {
        return { ...prev, scopes: prev.scopes.includes("*") ? [] : ["*"] }
      }
      const without = prev.scopes.filter((s) => s !== "*" && s !== scope)
      return {
        ...prev,
        scopes: prev.scopes.includes(scope) ? without : [...without, scope],
      }
    })
  }

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!form.name.trim()) { setFormError("Name is required."); return }
    if (form.scopes.length === 0) { setFormError("Select at least one scope."); return }
    setFormError(null)
    createMutation.mutate()
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>API Keys</CardTitle>
        <CardDescription>
          Long-lived org-scoped credentials for machine-to-machine control-plane access —
          scripts, CI/CD pipelines, and internal tools.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">

        {/* One-time reveal banner */}
        {revealed && (
          <div className="rounded-md border border-amber-300 bg-amber-50 dark:bg-amber-950/30 p-4 space-y-3">
            <p className="text-sm font-medium text-amber-800 dark:text-amber-300">
              Copy this key now — it will not be shown again.
            </p>
            <div className="flex items-center gap-2">
              <code className="flex-1 rounded border bg-background px-3 py-1.5 text-xs font-mono break-all select-all">
                {revealed.plaintext_key}
              </code>
              <Button type="button" size="icon" variant="outline" onClick={handleCopy}>
                {copied ? <Check className="h-4 w-4 text-green-600" /> : <Copy className="h-4 w-4" />}
              </Button>
            </div>
            <p className="text-xs text-muted-foreground">
              Use as{" "}
              <code className="font-mono">Authorization: Bearer {revealed.plaintext_key.slice(0, 12)}…</code>
            </p>
            <Button type="button" size="sm" variant="outline" onClick={() => setRevealed(null)}>
              I&apos;ve saved it
            </Button>
          </div>
        )}

        {/* Key list */}
        {isLoading ? (
          <div className="flex items-center gap-2 text-sm text-muted-foreground py-2">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading…
          </div>
        ) : keys.length === 0 && !showForm ? (
          <p className="text-sm text-muted-foreground">No API keys yet.</p>
        ) : (
          <div className="divide-y rounded-md border">
            {keys.map((key: ApiKey) => (
              <div key={key.id} className="flex items-start justify-between gap-3 p-3">
                <div className="min-w-0 space-y-1">
                  <div className="flex items-center gap-2 flex-wrap">
                    <KeyRound className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                    <span className="text-sm font-medium">{key.name}</span>
                    {key.revoked_at ? (
                      <span className="rounded-full bg-destructive/10 px-2 py-0.5 text-xs text-destructive">
                        revoked
                      </span>
                    ) : (
                      <span className="rounded-full bg-green-500/10 px-2 py-0.5 text-xs text-green-700 dark:text-green-400">
                        active
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-muted-foreground font-mono pl-5">
                    apex_{key.key_prefix}…
                  </p>
                  <div className="flex flex-wrap gap-1 pl-5">
                    {key.scopes.map((s) => (
                      <span
                        key={s}
                        className="rounded bg-muted px-1.5 py-0.5 text-xs font-mono text-muted-foreground"
                      >
                        {s}
                      </span>
                    ))}
                  </div>
                  <p className="text-xs text-muted-foreground pl-5">
                    Last used: {formatDate(key.last_used_at)}
                    {key.expires_at && <> · Expires: {formatDate(key.expires_at)}</>}
                  </p>
                </div>

                {!key.revoked_at && (
                  <div className="flex items-center gap-1 shrink-0">
                    {pendingRevoke === key.id ? (
                      <>
                        <Button
                          type="button"
                          variant="destructive"
                          size="sm"
                          className="text-xs h-7 px-2"
                          disabled={revokeMutation.isPending}
                          onClick={() => revokeMutation.mutate(key.id)}
                        >
                          {revokeMutation.isPending ? (
                            <Loader2 className="h-3 w-3 animate-spin" />
                          ) : (
                            "Confirm"
                          )}
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          className="text-xs h-7 px-2"
                          onClick={() => setPendingRevoke(null)}
                        >
                          Cancel
                        </Button>
                      </>
                    ) : (
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        className="h-7 w-7 text-muted-foreground hover:text-destructive"
                        onClick={() => setPendingRevoke(key.id)}
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}

        {/* Inline create form */}
        {showForm ? (
          <form onSubmit={handleSubmit} className="rounded-md border p-4 space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="ak-name">Name</Label>
              <Input
                id="ak-name"
                placeholder="e.g. CI pipeline"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
              />
            </div>
            <div className="space-y-1.5">
              <Label>Scopes</Label>
              <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                {VALID_SCOPES.map((scope) => (
                  <label
                    key={scope}
                    className="flex items-center gap-2 rounded border px-3 py-2 text-xs cursor-pointer hover:bg-muted/50"
                  >
                    <input
                      type="checkbox"
                      checked={form.scopes.includes(scope)}
                      onChange={() => toggleScope(scope)}
                      className="h-3.5 w-3.5 accent-primary"
                    />
                    <span className="font-mono">{scope}</span>
                  </label>
                ))}
              </div>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="ak-expires">
                Expires{" "}
                <span className="text-muted-foreground font-normal">(optional — leave blank for no expiry)</span>
              </Label>
              <Input
                id="ak-expires"
                type="datetime-local"
                value={form.expires_at}
                onChange={(e) => setForm({ ...form, expires_at: e.target.value })}
              />
            </div>
            {formError && <p className="text-sm text-destructive">{formError}</p>}
            <div className="flex gap-2">
              <Button type="submit" size="sm" disabled={createMutation.isPending}>
                {createMutation.isPending && <Loader2 className="mr-2 h-3 w-3 animate-spin" />}
                Create API key
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => {
                  setShowForm(false)
                  setForm(EMPTY_FORM)
                  setFormError(null)
                }}
              >
                Cancel
              </Button>
            </div>
          </form>
        ) : (
          <Button type="button" variant="outline" size="sm" onClick={() => setShowForm(true)}>
            <Plus className="mr-2 h-4 w-4" />
            Create API key
          </Button>
        )}
      </CardContent>
    </Card>
  )
}
