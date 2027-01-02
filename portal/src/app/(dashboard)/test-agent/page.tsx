"use client"

import { usePermissions } from "@/lib/hooks/usePermissions"
import * as React from "react"
import { useAgentStore } from "@/lib/store/agentStore"
import { agentsApi } from "@/lib/api/agents"
import { chatApi, type Attachment } from "@/lib/api/chat"
import { evaluationApi } from "@/lib/api/evaluation"
import type { Agent } from "@/lib/types/agent"
import type { Message as ChatMessageBase, ToolCall } from "@/lib/types/chat"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from "@/components/ui/card"
import { Textarea } from "@/components/ui/textarea"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { ConversationStateDebugPanel, type ErrorLogEntry } from "@/components/chat/ConversationStateDebugPanel"
import { Bot, Bookmark, Paperclip, X } from "lucide-react"
import Link from "next/link"
import { cn } from "@/lib/utils/cn"

type Usage = {
  input_tokens: number
  output_tokens: number
  total_tokens?: number | null
  cache_read_tokens?: number | null
  cache_creation_tokens?: number | null
}

type ChatMessage = ChatMessageBase & {
  iterations?: number
  usage?: Usage | null
  tool_calls?: ToolCall[]
  error?: boolean
  errorStatus?: number
  errorRaw?: unknown
  low_confidence?: boolean
}

function makeId() {
  // crypto.randomUUID is supported in modern browsers; fallback for safety
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(16).slice(2)}`
}

export default function TestAgentPage() {
  const canEdit = usePermissions().hasPermission("agents:edit")
  const { selectedAgentId, selectedAgent, setSelectedAgent } = useAgentStore()
  const [resolvedAgent, setResolvedAgent] = React.useState<Agent | null>(selectedAgent)
  const [messages, setMessages] = React.useState<ChatMessage[]>([])
  const [conversationId, setConversationId] = React.useState<string | null>(null)
  const [input, setInput] = React.useState("")
  const [isSending, setIsSending] = React.useState(false)
  const [attachments, setAttachments] = React.useState<Attachment[]>([])
  const fileInputRef = React.useRef<HTMLInputElement>(null)
  const [loadError, setLoadError] = React.useState<string | null>(null)
  const [saveModalOpen, setSaveModalOpen] = React.useState(false)
  const [saveLabel, setSaveLabel] = React.useState("")
  const [saveSubmitting, setSaveSubmitting] = React.useState(false)
  const [saveError, setSaveError] = React.useState<string | null>(null)
  const [saveSuccess, setSaveSuccess] = React.useState(false)
  const [errorLog, setErrorLog] = React.useState<ErrorLogEntry[]>([])
  const bottomRef = React.useRef<HTMLDivElement | null>(null)

  React.useEffect(() => {
    setResolvedAgent(selectedAgent)
  }, [selectedAgent])

  // New agent = new conversation (clear state so backend history is not mixed)
  React.useEffect(() => {
    setConversationId(null)
    setMessages([])
  }, [selectedAgentId])

  React.useEffect(() => {
    let cancelled = false

    async function resolveAgent() {
      if (selectedAgent) return
      if (!selectedAgentId) return

      try {
        setLoadError(null)
        const res = await agentsApi.get(selectedAgentId)
        if (cancelled) return
        setSelectedAgent(res.data)
        setResolvedAgent(res.data)
      } catch (e: any) {
        if (cancelled) return
        setLoadError(e?.response?.data?.detail || e?.message || "Failed to load agent")
      }
    }

    void resolveAgent()
    return () => {
      cancelled = true
    }
  }, [selectedAgent, selectedAgentId, setSelectedAgent])

  React.useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" })
  }, [messages.length])

  const agent = resolvedAgent

  if (!agent) {
    return (
      <div className="flex h-full flex-col items-center justify-center space-y-4">
        <Bot className="h-12 w-12 text-muted-foreground" />
        <div className="text-center space-y-2">
          <h2 className="text-2xl font-semibold">No Agent Selected</h2>
          <p className="text-muted-foreground">
            Please select an agent from the sidebar to start testing
          </p>
          {loadError && (
            <p className="text-sm text-destructive">{loadError}</p>
          )}
          <Button asChild className="mt-4">
            <Link href="/agents">Go to Agents</Link>
          </Button>
        </div>
      </div>
    )
  }

  const canSaveConversation =
    Boolean(conversationId) && messages.length > 0

  const handleSaveForEvaluation = () => {
    setSaveError(null)
    setSaveLabel("")
    setSaveModalOpen(true)
  }

  const handlePersistConversation = async () => {
    const label = saveLabel.trim()
    if (!label || !conversationId || !agent) return
    setSaveSubmitting(true)
    setSaveError(null)
    try {
      await evaluationApi.persistConversation({
        conversation_id: conversationId,
        label,
        agent_id: agent.id ?? undefined,
      })
      setSaveModalOpen(false)
      setSaveLabel("")
      setSaveSuccess(true)
      setTimeout(() => setSaveSuccess(false), 3000)
    } catch (e: unknown) {
      const detail =
        (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        (e as Error)?.message ||
        "Failed to save conversation"
      setSaveError(String(detail))
    } finally {
      setSaveSubmitting(false)
    }
  }

  const acceptedMimeTypes = agent?.accepted_mime_types ?? []
  const acceptsAttachments = acceptedMimeTypes.length > 0

  const handleFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files ?? [])
    if (!files.length) return
    files.forEach((file) => {
      const reader = new FileReader()
      reader.onload = () => {
        const dataUrl = reader.result as string
        const base64 = dataUrl.split(",")[1]
        setAttachments((prev) => [...prev, { filename: file.name, media_type: file.type, data: base64 }])
      }
      reader.readAsDataURL(file)
    })
    if (fileInputRef.current) fileInputRef.current.value = ""
  }

  const handleClear = async () => {
    if (agent && conversationId) {
      try {
        await chatApi.clearConversation(agent.id, conversationId)
      } catch {
        // Still clear UI; backend state may expire via TTL
      }
    }
    setMessages([])
    setConversationId(null)
    setInput("")
    setIsSending(false)
    setAttachments([])
    setErrorLog([])
  }

  const handleSend = async () => {
    const content = input.trim()
    if (!content) return
    if (isSending) return

    const currentConversationId = conversationId ?? makeId()
    if (!conversationId) setConversationId(currentConversationId)

    const pendingAttachments = [...attachments]
    const userMsg: ChatMessage = {
      id: makeId(),
      role: "user",
      content,
      timestamp: new Date().toISOString(),
    }

    setMessages((prev) => [...prev, userMsg])
    setInput("")
    setAttachments([])
    setIsSending(true)

    try {
      const res = await chatApi.sendMessage(agent.id, content, currentConversationId, pendingAttachments.length ? pendingAttachments : undefined)
      const data = res.data as {
        id: string
        role: "assistant"
        content: string
        timestamp: string
        tool_calls?: ToolCall[] | null
        iterations?: number
        usage?: Usage | null
        low_confidence?: boolean
      }

      const assistantMsg: ChatMessage = {
        id: data.id || makeId(),
        role: "assistant",
        content: data.content ?? "",
        timestamp: data.timestamp || new Date().toISOString(),
        tool_calls: data.tool_calls ?? undefined,
        iterations: data.iterations,
        usage: data.usage ?? null,
        low_confidence: data.low_confidence ?? false,
      }
      setMessages((prev) => [...prev, assistantMsg])
    } catch (e: any) {
      const status: number | undefined = e?.response?.status
      const rawData: unknown = e?.response?.data
      const detail =
        (typeof rawData === "object" && rawData !== null && "detail" in rawData
          ? String((rawData as { detail: unknown }).detail)
          : undefined) ||
        e?.message ||
        "Failed to send message"
      const timestamp = new Date().toISOString()
      const entry: ErrorLogEntry = {
        id: makeId(),
        timestamp,
        status,
        detail,
        raw: rawData ?? (e?.message ? { message: e.message } : undefined),
      }
      setErrorLog((prev) => [...prev, entry])
      const errorMsg: ChatMessage = {
        id: makeId(),
        role: "assistant",
        content: detail,
        timestamp,
        error: true,
        errorStatus: status,
        errorRaw: rawData,
      }
      setMessages((prev) => [...prev, errorMsg])
    } finally {
      setIsSending(false)
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold">Test Agent</h1>
          <p className="text-muted-foreground">
            Testing: <span className="font-medium">{agent.name}</span>
            {agent.model_ref?.connection?.name && agent.model_ref?.name && (
              <span className="text-muted-foreground">
                {" "}
                ({agent.model_ref.connection.name}/{agent.model_ref.name})
              </span>
            )}
          </p>
          <p className="text-sm text-muted-foreground">
            Tools: <span className="font-medium">{agent.tools?.length ?? 0}</span>
          </p>
        </div>
        <div className="flex items-center gap-2">
          {saveSuccess && (
            <span className="text-sm text-green-600 dark:text-green-400">
              Saved for evaluation
            </span>
          )}
          <ConversationStateDebugPanel
            agentId={agent.id}
            conversationId={conversationId}
            errorLog={errorLog}
            agentInfo={{
              name: agent.name,
              modelName: agent.model_ref?.name ?? undefined,
              connectionName: agent.model_ref?.connection?.name ?? undefined,
              toolCount: agent.tools?.length ?? 0,
              temperature: agent.temperature,
              maxTokens: agent.max_tokens,
              maxIterations: agent.max_iterations,
            }}
          />
          {canEdit && (
            <Button
              variant="outline"
              size="sm"
              onClick={handleSaveForEvaluation}
              disabled={!canSaveConversation}
              title={
                canSaveConversation
                  ? "Save this conversation for use in evaluation runs"
                  : "Start a conversation to save it for evaluation"
              }
            >
              <Bookmark className="mr-1.5 h-4 w-4" />
              Save for evaluation
            </Button>
          )}
          <Button
            variant="outline"
            onClick={() => void handleClear()}
            disabled={isSending && messages.length === 0}
          >
            Clear chat
          </Button>
        </div>
      </div>

      <Card className="flex flex-col">
        <CardHeader className="pb-3">
          <CardTitle className="text-lg">Conversation</CardTitle>
        </CardHeader>
        <CardContent className="flex-1 space-y-4 overflow-y-auto max-h-[65vh] pr-2">
          {messages.length === 0 ? (
            <div className="text-sm text-muted-foreground">
              Send a message to start chatting with this agent.
            </div>
          ) : (
            <div className="space-y-4">
              {messages.map((m) => (
                <div
                  key={m.id}
                  className={cn(
                    "flex w-full",
                    m.role === "user" ? "justify-end" : "justify-start"
                  )}
                >
                  <div
                    className={cn(
                      "max-w-[80%] rounded-lg px-3 py-2 text-sm whitespace-pre-wrap break-words",
                      m.role === "user"
                        ? "bg-primary text-primary-foreground"
                        : m.error
                          ? "bg-destructive/10 border border-destructive/40 text-foreground"
                          : "bg-muted text-foreground"
                    )}
                  >
                    {m.error ? (
                      <div className="space-y-1.5">
                        <div className="flex items-center gap-2">
                          {m.errorStatus && (
                            <span className="rounded bg-destructive px-1.5 py-0.5 text-[11px] font-bold text-destructive-foreground">
                              HTTP {m.errorStatus}
                            </span>
                          )}
                          <span className="text-xs font-medium text-destructive">Error</span>
                        </div>
                        <div className="break-words text-sm">{m.content}</div>
                        {m.content.includes("was rejected by the provider") && (
                          <Link
                            href={
                              agent.model_ref?.connection?.id
                                ? `/connections?replace=${agent.model_ref.connection.id}`
                                : "/connections"
                            }
                            className="inline-block text-sm font-medium text-primary underline"
                          >
                            Go to the connection to replace the key
                          </Link>
                        )}
                        {Boolean(m.errorRaw) && (
                          <details className="mt-1">
                            <summary className="cursor-pointer text-[11px] text-muted-foreground hover:text-foreground">
                              Raw response
                            </summary>
                            <pre className="mt-1 max-h-[20vh] overflow-auto rounded border bg-muted/60 p-1.5 text-[10px]">
                              {JSON.stringify(m.errorRaw, null, 2)}
                            </pre>
                          </details>
                        )}
                      </div>
                    ) : (
                      <div>
                        {m.role === "assistant" &&
                        !m.content?.trim() &&
                        m.tool_calls?.length
                          ? (() => {
                              const toolNames = m.tool_calls.map((tc) => tc.name).join(", ")
                              return (
                                <span className="italic text-muted-foreground">
                                  Looking up… ({toolNames})
                                </span>
                              )
                            })()
                          : m.content}
                      </div>
                    )}
                    <div className="mt-2 text-[11px] opacity-70">
                      {new Date(m.timestamp).toLocaleTimeString()}
                      {m.role === "assistant" && typeof m.iterations === "number" && (
                        <span> · iters {m.iterations}</span>
                      )}
                      {m.role === "assistant" && m.usage && (
                        <span>
                          {" "}
                          · tokens {m.usage.input_tokens}/{m.usage.output_tokens}
                        </span>
                      )}
                      {m.role === "assistant" && m.low_confidence && (
                        <span className="ml-1.5 inline-flex items-center gap-0.5 rounded-full bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-700 dark:bg-amber-900/30 dark:text-amber-400 opacity-100">
                          ⚠ low confidence
                        </span>
                      )}
                    </div>

                    {m.role === "assistant" && m.tool_calls && m.tool_calls.length > 0 && (
                      <details className="mt-2" open>
                        <summary className="cursor-pointer text-[11px] opacity-80">
                          Tool calls ({m.tool_calls.length})
                        </summary>
                        <div className="mt-2 space-y-2 text-[12px]">
                          {m.tool_calls.map((tc) => (
                            <div key={tc.id} className="rounded-md border bg-background/60 p-2 space-y-1.5">
                              <div className="font-semibold">{tc.name}</div>
                              <details>
                                <summary className="cursor-pointer text-[11px] text-muted-foreground">Arguments</summary>
                                <pre className="mt-1 overflow-x-auto text-[11px] opacity-90">
                                  {JSON.stringify(tc.arguments ?? {}, null, 2)}
                                </pre>
                              </details>
                              {tc.result !== undefined && tc.result !== null ? (
                                <div>
                                  <div className="text-[11px] font-medium text-green-700 dark:text-green-400">
                                    Result (sent to LLM)
                                  </div>
                                  <pre className="mt-0.5 max-h-[12rem] overflow-auto rounded bg-green-50 dark:bg-green-950/30 border border-green-200 dark:border-green-900 p-1.5 text-[11px] whitespace-pre-wrap break-words">
                                    {typeof tc.result === "string"
                                      ? tc.result
                                      : JSON.stringify(tc.result, null, 2)}
                                  </pre>
                                </div>
                              ) : (
                                <div className="text-[11px] text-amber-600 dark:text-amber-400">
                                  No result captured
                                </div>
                              )}
                            </div>
                          ))}
                        </div>
                      </details>
                    )}
                  </div>
                </div>
              ))}
              <div ref={bottomRef} />
            </div>
          )}
        </CardContent>
        <CardFooter className="flex flex-col gap-2">
          {attachments.length > 0 && (
            <div className="flex w-full flex-wrap gap-1.5">
              {attachments.map((att, idx) => (
                <span
                  key={idx}
                  className="inline-flex items-center gap-1 rounded-full border bg-muted px-2.5 py-1 text-xs"
                >
                  <Paperclip className="h-3 w-3 shrink-0" aria-hidden />
                  <span className="max-w-[160px] truncate">{att.filename}</span>
                  <button
                    type="button"
                    onClick={() => setAttachments((prev) => prev.filter((_, i) => i !== idx))}
                    className="ml-0.5 rounded-full text-muted-foreground hover:text-foreground"
                    aria-label={`Remove ${att.filename}`}
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))}
            </div>
          )}
          <Textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Type a message… (Enter to send, Shift+Enter for newline)"
            disabled={isSending}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault()
                void handleSend()
              }
            }}
            className="min-h-[90px]"
          />
          <div className="flex w-full items-center justify-end gap-2">
            {acceptsAttachments && (
              <>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept={acceptedMimeTypes.join(",")}
                  multiple
                  className="hidden"
                  onChange={handleFileSelect}
                  aria-label="Attach file"
                />
                <Button
                  variant="outline"
                  size="icon"
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={isSending}
                  aria-label="Attach file"
                >
                  <Paperclip className="h-4 w-4" />
                </Button>
              </>
            )}
            <Button onClick={handleSend} disabled={isSending || input.trim().length === 0}>
              {isSending ? "Sending…" : "Send"}
            </Button>
          </div>
        </CardFooter>
      </Card>

      <Dialog open={saveModalOpen} onOpenChange={setSaveModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>Save for evaluation</DialogTitle>
            <DialogDescription>
              Give this conversation a label so you can select it when creating an
              evaluation run.
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-4 py-2">
            <div className="grid gap-2">
              <Label htmlFor="save-label">Label (required)</Label>
              <Input
                id="save-label"
                value={saveLabel}
                onChange={(e) => setSaveLabel(e.target.value)}
                placeholder="e.g. Support example 1"
                disabled={saveSubmitting}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault()
                    if (saveLabel.trim()) void handlePersistConversation()
                  }
                }}
              />
            </div>
            {saveError && (
              <p className="text-sm text-destructive">{saveError}</p>
            )}
          </div>
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => setSaveModalOpen(false)}
              disabled={saveSubmitting}
            >
              Cancel
            </Button>
            <Button
              onClick={() => void handlePersistConversation()}
              disabled={saveSubmitting || !saveLabel.trim()}
            >
              {saveSubmitting ? "Saving…" : "Save"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
