"use client"

import * as React from "react"
import { chatApi, type ConversationStateResponse } from "@/lib/api/chat"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Bug, ChevronLeft, RefreshCw } from "lucide-react"
import { cn } from "@/lib/utils/cn"

const PANEL_WIDTH = 420

export type ErrorLogEntry = {
  id: string
  timestamp: string
  status?: number
  detail: string
  raw?: unknown
}

export type AgentDebugInfo = {
  name: string
  modelName?: string
  connectionName?: string
  toolCount: number
  temperature?: number | null
  maxTokens?: number | null
  maxIterations?: number | null
}

type Props = {
  agentId: string
  conversationId: string | null
  agentInfo?: AgentDebugInfo
  errorLog?: ErrorLogEntry[]
  className?: string
}

export function ConversationStateDebugPanel({
  agentId,
  conversationId,
  agentInfo,
  errorLog = [],
  className,
}: Props) {
  const [open, setOpen] = React.useState(false)
  const [state, setState] = React.useState<ConversationStateResponse | null>(null)
  const [loading, setLoading] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [showRawJson, setShowRawJson] = React.useState(false)
  const prevErrorCount = React.useRef(0)

  React.useEffect(() => {
    if (errorLog.length > prevErrorCount.current) {
      setOpen(true)
    }
    prevErrorCount.current = errorLog.length
  }, [errorLog.length])

  const fetchState = React.useCallback(async () => {
    if (!conversationId) return
    setLoading(true)
    setError(null)
    try {
      const res = await chatApi.getConversationState(agentId, conversationId)
      setState(res.data)
    } catch (e: unknown) {
      const err = e as { response?: { data?: { detail?: string }; status?: number } }
      const detail =
        err?.response?.data?.detail ??
        (err?.response?.status === 404
          ? "Not found or expired"
          : "Failed to load state")
      setError(String(detail))
      setState(null)
    } finally {
      setLoading(false)
    }
  }, [agentId, conversationId])

  React.useEffect(() => {
    if (open && conversationId) void fetchState()
  }, [open, conversationId, fetchState])

  const hasConversation = Boolean(conversationId)

  return (
    <div className={cn("relative", className)}>
      <Button
        variant="outline"
        size="sm"
        onClick={() => setOpen((o) => !o)}
        disabled={!hasConversation && errorLog.length === 0}
        title={hasConversation ? "Toggle debug panel" : "Start a conversation to see state"}
        className="gap-2 relative"
      >
        <Bug className="h-4 w-4" />
        Debug
        {errorLog.length > 0 && (
          <span className="absolute -top-1.5 -right-1.5 flex h-4 w-4 items-center justify-center rounded-full bg-destructive text-[10px] font-bold text-destructive-foreground">
            {errorLog.length > 9 ? "9+" : errorLog.length}
          </span>
        )}
      </Button>

      <div
        className={cn(
          "fixed top-0 right-0 z-50 h-full bg-background border-l shadow-lg transition-transform duration-200 ease-out flex flex-col",
          open ? "translate-x-0" : "translate-x-full"
        )}
        style={{ width: PANEL_WIDTH, maxWidth: "100vw" }}
      >
        <div className="flex items-center justify-between gap-2 border-b px-3 py-2">
          <span className="text-sm font-medium">Debug panel</span>
          <div className="flex items-center gap-1">
            <Button
              variant="ghost"
              size="icon"
              className="h-8 w-8"
              onClick={() => open && conversationId && void fetchState()}
              disabled={!conversationId || loading}
              title="Refresh"
            >
              <RefreshCw className={cn("h-4 w-4", loading && "animate-spin")} />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              className="h-8 w-8"
              onClick={() => setOpen(false)}
              title="Close"
            >
              <ChevronLeft className="h-4 w-4" />
            </Button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-3 space-y-4">
          {agentInfo && (
            <Card>
              <CardHeader className="py-2 px-3">
                <CardTitle className="text-sm">Agent config</CardTitle>
              </CardHeader>
              <CardContent className="py-0 px-3 pb-3 text-xs space-y-1">
                <Row label="name" value={agentInfo.name} />
                {agentInfo.connectionName && <Row label="connection" value={agentInfo.connectionName} />}
                {agentInfo.modelName && <Row label="model" value={agentInfo.modelName} />}
                <Row label="tools" value={String(agentInfo.toolCount)} />
                {agentInfo.temperature != null && <Row label="temperature" value={String(agentInfo.temperature)} />}
                {agentInfo.maxTokens != null && <Row label="max_tokens" value={String(agentInfo.maxTokens)} />}
                {agentInfo.maxIterations != null && <Row label="max_iterations" value={String(agentInfo.maxIterations)} />}
              </CardContent>
            </Card>
          )}

          {errorLog.length > 0 && (
            <Card className="border-destructive/40">
              <CardHeader className="py-2 px-3">
                <CardTitle className="text-sm text-destructive">
                  Error log ({errorLog.length})
                </CardTitle>
              </CardHeader>
              <CardContent className="py-0 px-3 pb-3 space-y-2 max-h-[40vh] overflow-y-auto">
                {errorLog.map((entry) => (
                  <ErrorLogItem key={entry.id} entry={entry} />
                ))}
              </CardContent>
            </Card>
          )}

          {!conversationId ? (
            <p className="text-sm text-muted-foreground">
              No active conversation. Send a message to see Redis state.
            </p>
          ) : error ? (
            <p className="text-sm text-destructive">{error}</p>
          ) : state ? (
            <>
              <Card>
                <CardHeader className="py-2 px-3">
                  <CardTitle className="text-sm">Redis metadata</CardTitle>
                </CardHeader>
                <CardContent className="py-0 px-3 pb-3 text-xs space-y-1">
                  <Row label="conversation_id" value={state.metadata.conversation_id} />
                  <Row label="user_id" value={state.metadata.user_id} />
                  <Row label="agent_id" value={state.metadata.agent_id} />
                  <Row label="created_at" value={state.metadata.created_at} />
                  <Row label="last_activity_at" value={state.metadata.last_activity_at} />
                  <Row label="message_count" value={String(state.metadata.message_count)} />
                </CardContent>
              </Card>

              <Card>
                <CardHeader className="py-2 px-3 flex flex-row items-center justify-between">
                  <CardTitle className="text-sm">Messages ({state.messages.length})</CardTitle>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="text-xs h-7"
                    onClick={() => setShowRawJson((v) => !v)}
                  >
                    {showRawJson ? "List" : "Raw JSON"}
                  </Button>
                </CardHeader>
                <CardContent className="py-0 px-3 pb-3">
                  {showRawJson ? (
                    <pre className="text-[11px] overflow-x-auto rounded border bg-muted/50 p-2 max-h-[40vh] overflow-y-auto">
                      {JSON.stringify(state.messages, null, 2)}
                    </pre>
                  ) : (
                    <ul className="space-y-2 text-xs max-h-[40vh] overflow-y-auto">
                      {state.messages.map((msg, i) => (
                        <MessageItem key={i} msg={msg} />
                      ))}
                    </ul>
                  )}
                </CardContent>
              </Card>
            </>
          ) : loading ? (
            <p className="text-sm text-muted-foreground">Loading…</p>
          ) : null}
        </div>
      </div>

      {open && (
        <button
          type="button"
          className="fixed inset-0 z-40 bg-black/20"
          aria-label="Close panel"
          onClick={() => setOpen(false)}
        />
      )}
    </div>
  )
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex gap-2 break-all">
      <span className="text-muted-foreground shrink-0">{label}:</span>
      <span className="min-w-0">{value}</span>
    </div>
  )
}

function MessageItem({ msg }: { msg: Record<string, unknown> }) {
  const role = String(msg.role ?? "?")
  const toolCalls = Array.isArray(msg.tool_calls) ? msg.tool_calls as Record<string, unknown>[] : null
  const isToolCallMsg = role === "assistant" && toolCalls && toolCalls.length > 0
  const isToolResult = role === "tool"
  const content = typeof msg.content === "string" ? msg.content : JSON.stringify(msg.content ?? "")

  if (isToolResult) {
    return (
      <li className="rounded border border-green-300 dark:border-green-800 bg-green-50 dark:bg-green-950/30 p-2 space-y-1">
        <div className="flex items-center gap-2">
          <span className="text-[10px] font-bold uppercase tracking-wide text-green-700 dark:text-green-400">
            Tool result → LLM
          </span>
          {Boolean(msg.tool_call_id) && (
            <span className="text-[10px] text-muted-foreground font-mono">
              {String(msg.tool_call_id).slice(-8)}
            </span>
          )}
        </div>
        <pre className="whitespace-pre-wrap break-words text-[11px] max-h-[12rem] overflow-y-auto">
          {content}
        </pre>
      </li>
    )
  }

  if (isToolCallMsg) {
    return (
      <li className="rounded border border-blue-300 dark:border-blue-800 bg-blue-50 dark:bg-blue-950/30 p-2 space-y-1.5">
        <div className="text-[10px] font-bold uppercase tracking-wide text-blue-700 dark:text-blue-400">
          LLM → tool call
        </div>
        {toolCalls.map((tc, i) => {
          const fnName = String((tc.function as Record<string, unknown>)?.name ?? tc.name ?? "?")
          const fnArgs = (tc.function as Record<string, unknown>)?.arguments ?? tc.arguments ?? {}
          const tcId = String(tc.id ?? "")
          return (
            <details key={i}>
              <summary className="cursor-pointer font-medium text-[12px]">
                {fnName}
                <span className="ml-2 font-mono text-[10px] text-muted-foreground">{tcId.slice(-8)}</span>
              </summary>
              <pre className="mt-1 overflow-x-auto rounded border bg-background/60 p-1.5 text-[11px]">
                {JSON.stringify(fnArgs, null, 2)}
              </pre>
            </details>
          )
        })}
        {content && (
          <div className="text-[11px] italic text-muted-foreground">{content}</div>
        )}
      </li>
    )
  }

  const preview = content.length > 200 ? content.slice(0, 200) + "…" : content
  const roleColor =
    role === "user"
      ? "text-primary"
      : role === "assistant"
        ? "text-foreground"
        : "text-muted-foreground"

  return (
    <li className="rounded border bg-muted/30 p-2">
      <div className={cn("text-[10px] font-bold uppercase tracking-wide mb-1", roleColor)}>
        {role}
      </div>
      <div className="whitespace-pre-wrap break-words text-[11px]">{preview}</div>
    </li>
  )
}

function ErrorLogItem({ entry }: { entry: ErrorLogEntry }) {
  const time = new Date(entry.timestamp).toLocaleTimeString()
  const statusLabel = entry.status ? `HTTP ${entry.status}` : "Error"
  return (
    <div className="rounded border border-destructive/30 bg-destructive/5 p-2 text-xs space-y-1">
      <div className="flex items-center gap-2">
        <span className="font-semibold text-destructive">{statusLabel}</span>
        <span className="text-muted-foreground">{time}</span>
      </div>
      <div className="break-words text-foreground">{entry.detail}</div>
      {Boolean(entry.raw) && (
        <details className="mt-1">
          <summary className="cursor-pointer text-muted-foreground hover:text-foreground">
            Raw response
          </summary>
          <pre className="mt-1 overflow-x-auto rounded border bg-muted/50 p-1.5 text-[10px] max-h-[20vh] overflow-y-auto">
            {JSON.stringify(entry.raw, null, 2)}
          </pre>
        </details>
      )}
    </div>
  )
}
