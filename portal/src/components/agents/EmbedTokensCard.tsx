"use client"

import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { publicTokensApi } from "@/lib/api/agents"
import type { AgentPublicToken, AgentPublicTokenCreateResponse } from "@/lib/types/agent"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Loader2, Plus, Trash2, Copy, Check, KeyRound, Code2 } from "lucide-react"

function formatDate(iso: string | null): string {
  if (!iso) return "—"
  return new Date(iso).toLocaleString(undefined, {
    month: "short", day: "numeric", hour: "2-digit", minute: "2-digit",
  })
}

const EMPTY_FORM = { name: "", allowed_origins: "", rate_limit_per_min: "" }
const EMPTY_SNIPPET_CONFIG = { theme: "light" as "light" | "dark", position: "bottom-right" as "bottom-right" | "bottom-left", welcomeMessage: "Hi! How can I help you today?" }

function buildSnippet(
  tokenValue: string,
  agentId: string,
  config: typeof EMPTY_SNIPPET_CONFIG,
): string {
  const src = typeof window !== "undefined" ? `${window.location.origin}/widget.js` : "/widget.js"
  const apiBase =
    process.env.NEXT_PUBLIC_API_URL || (typeof window !== "undefined" ? window.location.origin : "")
  return [
    `<script`,
    `  src="${src}"`,
    `  data-agent-id="${agentId}"`,
    `  data-token="${tokenValue}"`,
    `  data-api-base="${apiBase}"`,
    `  data-welcome-message="${config.welcomeMessage}"`,
    `  data-theme="${config.theme}"`,
    `  data-position="${config.position}"`,
    `  async`,
    `></script>`,
  ].join("\n")
}

interface Props { agentId: string }

export function EmbedTokensCard({ agentId }: Props) {
  const queryClient = useQueryClient()
  const [showForm, setShowForm] = useState(false)
  const [form, setForm] = useState(EMPTY_FORM)
  const [formError, setFormError] = useState<string | null>(null)
  const [revealed, setRevealed] = useState<AgentPublicTokenCreateResponse | null>(null)
  const [copied, setCopied] = useState(false)
  const [snippetConfig, setSnippetConfig] = useState(EMPTY_SNIPPET_CONFIG)
  const [snippetCopied, setSnippetCopied] = useState(false)
  const [expandedSnippet, setExpandedSnippet] = useState<string | null>(null)

  const { data: tokens = [], isLoading } = useQuery({
    queryKey: ["public-tokens", agentId],
    queryFn: () => publicTokensApi.list(agentId).then((r) => r.data),
    enabled: !!agentId,
  })

  const invalidate = () =>
    queryClient.invalidateQueries({ queryKey: ["public-tokens", agentId] })

  const createMutation = useMutation({
    mutationFn: () => {
      const origins = form.allowed_origins
        .split("\n")
        .map((s) => s.trim())
        .filter(Boolean)
      const rateLimit = form.rate_limit_per_min
        ? parseInt(form.rate_limit_per_min, 10)
        : undefined
      return publicTokensApi.create(agentId, {
        name: form.name.trim(),
        allowed_origins: origins,
        rate_limit_per_min: rateLimit ?? null,
      })
    },
    onSuccess: (res) => {
      invalidate()
      setShowForm(false)
      setForm(EMPTY_FORM)
      setFormError(null)
      setRevealed(res.data)
    },
    onError: (err: any) => {
      setFormError(err?.response?.data?.detail ?? "Failed to create token.")
    },
  })

  const revokeMutation = useMutation({
    mutationFn: (tokenId: string) => publicTokensApi.revoke(agentId, tokenId),
    onSuccess: invalidate,
  })

  const handleCopy = () => {
    if (!revealed) return
    navigator.clipboard.writeText(revealed.plaintext_token)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  const handleCopySnippet = (snippet: string) => {
    navigator.clipboard.writeText(snippet)
    setSnippetCopied(true)
    setTimeout(() => setSnippetCopied(false), 2000)
  }

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!form.name.trim()) { setFormError("Name is required."); return }
    setFormError(null)
    createMutation.mutate()
  }

  return (
    <Card className="max-w-2xl">
      <CardHeader>
        <CardTitle>Embed &amp; Tokens</CardTitle>
        <CardDescription>
          Per-agent credentials for external products. Each token reaches exactly this agent
          and can be scoped to specific domains.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">

        {/* One-time reveal + snippet generator */}
        {revealed && (
          <div className="rounded-md border border-amber-300 bg-amber-50 dark:bg-amber-950/30 p-4 space-y-4">
            <div className="space-y-3">
              <p className="text-sm font-medium text-amber-800 dark:text-amber-300">
                Copy this token now — it will not be shown again.
              </p>
              <div className="flex items-center gap-2">
                <code className="flex-1 rounded bg-background border px-3 py-1.5 text-xs font-mono break-all select-all">
                  {revealed.plaintext_token}
                </code>
                <Button type="button" size="icon" variant="outline" onClick={handleCopy}>
                  {copied ? <Check className="h-4 w-4 text-green-600" /> : <Copy className="h-4 w-4" />}
                </Button>
              </div>
              <Button type="button" size="sm" variant="outline" onClick={() => setRevealed(null)}>
                I&apos;ve saved it
              </Button>
            </div>

            {/* Snippet generator — only shown while plaintext token is in hand */}
            <div className="border-t border-amber-200 dark:border-amber-800 pt-4 space-y-3">
              <p className="text-sm font-medium text-amber-800 dark:text-amber-300 flex items-center gap-1.5">
                <Code2 className="h-4 w-4" /> Embed snippet
              </p>

              <div className="grid grid-cols-2 gap-3">
                <div className="space-y-1">
                  <Label className="text-xs">Theme</Label>
                  <select
                    className="w-full h-8 rounded-md border border-input bg-background px-2 text-xs focus:outline-none focus:ring-2 focus:ring-ring"
                    value={snippetConfig.theme}
                    onChange={(e) => setSnippetConfig((c) => ({ ...c, theme: e.target.value as "light" | "dark" }))}
                  >
                    <option value="light">Light</option>
                    <option value="dark">Dark</option>
                  </select>
                </div>
                <div className="space-y-1">
                  <Label className="text-xs">Position</Label>
                  <select
                    className="w-full h-8 rounded-md border border-input bg-background px-2 text-xs focus:outline-none focus:ring-2 focus:ring-ring"
                    value={snippetConfig.position}
                    onChange={(e) => setSnippetConfig((c) => ({ ...c, position: e.target.value as "bottom-right" | "bottom-left" }))}
                  >
                    <option value="bottom-right">Bottom right</option>
                    <option value="bottom-left">Bottom left</option>
                  </select>
                </div>
              </div>

              <div className="space-y-1">
                <Label className="text-xs">Welcome message</Label>
                <Input
                  className="h-8 text-xs"
                  value={snippetConfig.welcomeMessage}
                  onChange={(e) => setSnippetConfig((c) => ({ ...c, welcomeMessage: e.target.value }))}
                  placeholder="Hi! How can I help you today?"
                />
              </div>

              <div className="relative">
                <pre className="rounded bg-background border px-3 py-2.5 text-xs font-mono whitespace-pre overflow-x-auto select-all leading-5">
                  {buildSnippet(revealed.plaintext_token, agentId, snippetConfig)}
                </pre>
                <Button
                  type="button"
                  size="icon"
                  variant="outline"
                  className="absolute top-2 right-2 h-7 w-7"
                  onClick={() => handleCopySnippet(buildSnippet(revealed.plaintext_token, agentId, snippetConfig))}
                >
                  {snippetCopied ? <Check className="h-3.5 w-3.5 text-green-600" /> : <Copy className="h-3.5 w-3.5" />}
                </Button>
              </div>
            </div>
          </div>
        )}

        {/* Token list */}
        {isLoading ? (
          <div className="flex items-center gap-2 text-sm text-muted-foreground py-2">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading tokens…
          </div>
        ) : tokens.length === 0 && !showForm ? (
          <p className="text-sm text-muted-foreground">
            No tokens yet. Create one to embed this agent in an external product.
          </p>
        ) : (
          <div className="divide-y rounded-md border">
            {tokens.map((token: AgentPublicToken) => (
              <div key={token.id}>
                <div className="flex items-start justify-between gap-3 p-3">
                  <div className="min-w-0 space-y-0.5">
                    <div className="flex items-center gap-2">
                      <KeyRound className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                      <span className="text-sm font-medium truncate">{token.name}</span>
                      {!token.enabled || token.revoked_at ? (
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
                      apx_pub_{token.token_prefix}…
                    </p>
                    <p className="text-xs text-muted-foreground pl-5">
                      Last used: {formatDate(token.last_used_at)}
                      {token.allowed_origins.length > 0 && (
                        <> · {token.allowed_origins.join(", ")}</>
                      )}
                    </p>
                  </div>
                  {!token.revoked_at && (
                    <div className="flex items-center gap-1 shrink-0">
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8 text-muted-foreground hover:text-foreground"
                        title="Show embed snippet"
                        onClick={() => setExpandedSnippet(expandedSnippet === token.id ? null : token.id)}
                      >
                        <Code2 className="h-4 w-4" />
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8 text-muted-foreground hover:text-destructive"
                        disabled={revokeMutation.isPending}
                        onClick={() => revokeMutation.mutate(token.id)}
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </div>
                  )}
                </div>
                {expandedSnippet === token.id && (
                  <div className="border-t px-3 pb-3 pt-2 space-y-1.5 bg-muted/30">
                    <p className="text-xs text-muted-foreground">
                      Replace <code className="bg-muted px-1 rounded">{"<your token>"}</code> with your token (re-issue if lost).
                    </p>
                    <div className="relative">
                      <pre className="rounded bg-background border px-3 py-2.5 text-xs font-mono whitespace-pre overflow-x-auto leading-5">
                        {buildSnippet("<your token>", agentId, EMPTY_SNIPPET_CONFIG)}
                      </pre>
                      <Button
                        type="button"
                        size="icon"
                        variant="outline"
                        className="absolute top-2 right-2 h-7 w-7"
                        onClick={() => handleCopySnippet(buildSnippet("<your token>", agentId, EMPTY_SNIPPET_CONFIG))}
                      >
                        {snippetCopied ? <Check className="h-3.5 w-3.5 text-green-600" /> : <Copy className="h-3.5 w-3.5" />}
                      </Button>
                    </div>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}

        {/* Inline create form */}
        {showForm ? (
          <form onSubmit={handleSubmit} className="rounded-md border p-4 space-y-3">
            <div className="space-y-1">
              <Label htmlFor="token-name">Name</Label>
              <Input
                id="token-name"
                placeholder="e.g. producta.com prod"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="token-origins">
                Allowed origins <span className="text-muted-foreground font-normal">(one per line, empty = any)</span>
              </Label>
              <textarea
                id="token-origins"
                rows={3}
                placeholder={"https://producta.com\nhttps://staging.producta.com"}
                value={form.allowed_origins}
                onChange={(e) => setForm({ ...form, allowed_origins: e.target.value })}
                className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring resize-none"
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="token-rate">
                Rate limit (req/min) <span className="text-muted-foreground font-normal">(empty = default 20)</span>
              </Label>
              <Input
                id="token-rate"
                type="number"
                min={1}
                placeholder="20"
                value={form.rate_limit_per_min}
                onChange={(e) => setForm({ ...form, rate_limit_per_min: e.target.value })}
              />
            </div>
            {formError && <p className="text-sm text-destructive">{formError}</p>}
            <div className="flex gap-2">
              <Button type="submit" size="sm" disabled={createMutation.isPending}>
                {createMutation.isPending && <Loader2 className="mr-2 h-3 w-3 animate-spin" />}
                Create token
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => { setShowForm(false); setForm(EMPTY_FORM); setFormError(null) }}
              >
                Cancel
              </Button>
            </div>
          </form>
        ) : (
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => setShowForm(true)}
          >
            <Plus className="mr-2 h-4 w-4" />
            New token
          </Button>
        )}
      </CardContent>
    </Card>
  )
}
