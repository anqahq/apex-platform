"use client"

import * as React from "react"
import { useRouter } from "next/navigation"
import { useQuery } from "@tanstack/react-query"
import { LogOut, User, Bot, Send, Loader2, Paperclip, X } from "lucide-react"
import { agentsApi } from "@/lib/api/agents"
import { chatApi, type Attachment } from "@/lib/api/chat"
import type { Agent } from "@/lib/types/agent"
import { useAuth } from "@/lib/hooks/useAuth"
import { Button } from "@/components/ui/button"
import { Textarea } from "@/components/ui/textarea"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
type ChatMessage = {
  id: string
  role: string
  content: string
  attachmentNames?: string[]
  error?: boolean
}

function makeId() {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(16).slice(2)}`
}

export function ConsumerChat() {
  const router = useRouter()
  const { user, logout } = useAuth()

  const { data: agent, isLoading: agentLoading, error: agentError } = useQuery({
    queryKey: ["default-agent"],
    queryFn: async () => {
      const res = await agentsApi.getDefault()
      return res.data as Agent
    },
  })

  const [messages, setMessages] = React.useState<ChatMessage[]>([])
  const [conversationId, setConversationId] = React.useState<string | null>(null)
  const [input, setInput] = React.useState("")
  const [isSending, setIsSending] = React.useState(false)
  const [attachments, setAttachments] = React.useState<Attachment[]>([])
  const fileInputRef = React.useRef<HTMLInputElement>(null)
  const messagesEndRef = React.useRef<HTMLDivElement>(null)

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
        setAttachments((prev) => [
          ...prev,
          { filename: file.name, media_type: file.type, data: base64 },
        ])
      }
      reader.readAsDataURL(file)
    })
    if (fileInputRef.current) fileInputRef.current.value = ""
  }

  React.useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" })
  }, [messages.length])

  const sendMessage = async () => {
    const content = input.trim()
    if (!content || !agent || isSending) return

    const currentConversationId = conversationId ?? makeId()
    if (!conversationId) setConversationId(currentConversationId)

    const pendingAttachments = [...attachments]
    const userMessage: ChatMessage = {
      id: makeId(),
      role: "user",
      content,
      attachmentNames: pendingAttachments.length ? pendingAttachments.map((a) => a.filename) : undefined,
    }
    setMessages((prev) => [...prev, userMessage])
    setInput("")
    setAttachments([])
    setIsSending(true)

    try {
      const res = await chatApi.sendMessage(agent.id, content, currentConversationId, pendingAttachments.length ? pendingAttachments : undefined)
      const data = res.data as { id?: string; role?: string; content?: string; timestamp?: string }
      setMessages((prev) => [
        ...prev,
        {
          id: data.id || makeId(),
          role: "assistant",
          content: data.content ?? "",
        },
      ])
    } catch (e: unknown) {
      const detail =
        (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        (e as Error)?.message ||
        "Something went wrong. Please try again."
      setMessages((prev) => [
        ...prev,
        { id: makeId(), role: "assistant", content: detail, error: true },
      ])
    } finally {
      setIsSending(false)
    }
  }

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault()
      void sendMessage()
    }
  }

  const handleLogout = async () => {
    await logout()
    router.push("/login")
  }

  if (agentLoading) {
    return (
      <div className="flex h-screen items-center justify-center">
        <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" aria-hidden />
        <span className="sr-only">Loading assistant</span>
      </div>
    )
  }

  if (agentError || !agent) {
    return (
      <div className="flex h-screen flex-col items-center justify-center gap-2 px-6 text-center text-muted-foreground">
        <p>No assistant is available yet.</p>
        <p className="max-w-sm text-sm">
          Ask your organization admin to create an agent and set it as the default for chat.
        </p>
      </div>
    )
  }

  return (
    <div className="flex h-screen flex-col">
      <header className="flex items-center justify-between gap-3 border-b px-4 py-3 sm:px-6 sm:py-4">
        <div className="flex min-w-0 flex-1 items-center gap-3">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-primary text-primary-foreground">
            <Bot className="h-5 w-5" aria-hidden />
          </div>
          <div className="min-w-0">
            <div className="truncate font-semibold">{agent.name}</div>
            {agent.description ? (
              <div className="truncate text-sm text-muted-foreground">{agent.description}</div>
            ) : null}
          </div>
        </div>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon" className="shrink-0 rounded-full" aria-label="Account menu">
              <User className="h-5 w-5" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-56">
            <DropdownMenuLabel>
              <div className="flex flex-col space-y-1">
                <p className="text-sm font-medium">{user?.name || "Account"}</p>
                <p className="text-xs font-normal text-muted-foreground">{user?.email}</p>
              </div>
            </DropdownMenuLabel>
            <DropdownMenuSeparator />
            <DropdownMenuItem onClick={() => void handleLogout()}>
              <LogOut className="mr-2 h-4 w-4" />
              Sign out
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </header>

      <div className="flex flex-1 flex-col overflow-hidden">
        <div className="flex-1 space-y-4 overflow-y-auto p-4 sm:p-6">
          {messages.length === 0 ? (
            <div className="flex h-full min-h-[12rem] items-center justify-center text-muted-foreground">
              Start a conversation with {agent.name}
            </div>
          ) : null}
          {messages.map((msg) => (
            <div
              key={msg.id}
              className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}
            >
              <div
                className={`max-w-[85%] rounded-lg px-4 py-2 text-sm break-words whitespace-pre-wrap sm:max-w-[70%] ${
                  msg.role === "user"
                    ? "bg-primary text-primary-foreground"
                    : msg.error
                      ? "bg-destructive/10 text-destructive"
                      : "bg-muted"
                }`}
              >
                {msg.content}
                {msg.attachmentNames?.length ? (
                  <div className="mt-1.5 flex flex-wrap gap-1">
                    {msg.attachmentNames.map((name) => (
                      <span
                        key={name}
                        className="inline-flex items-center gap-1 rounded bg-primary-foreground/20 px-1.5 py-0.5 text-[11px]"
                      >
                        <Paperclip className="h-3 w-3" aria-hidden />
                        {name}
                      </span>
                    ))}
                  </div>
                ) : null}
              </div>
            </div>
          ))}
          {isSending ? (
            <div className="flex justify-start">
              <div className="rounded-lg bg-muted px-4 py-2">
                <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" aria-hidden />
                <span className="sr-only">Assistant is typing</span>
              </div>
            </div>
          ) : null}
          <div ref={messagesEndRef} />
        </div>

        <div className="border-t p-4">
          <div className="mx-auto max-w-3xl space-y-2">
            {attachments.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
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
            <div className="flex gap-2">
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
                    type="button"
                    variant="outline"
                    size="icon"
                    onClick={() => fileInputRef.current?.click()}
                    disabled={isSending}
                    aria-label="Attach file"
                  >
                    <Paperclip className="h-4 w-4" />
                  </Button>
                </>
              )}
              <Textarea
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={handleKeyDown}
                placeholder="Type a message..."
                className="min-h-[44px] max-h-32 resize-none"
                rows={1}
                disabled={isSending}
                aria-label="Message"
              />
              <Button
                type="button"
                onClick={() => void sendMessage()}
                disabled={isSending || !input.trim()}
                size="icon"
                aria-label="Send message"
              >
                <Send className="h-4 w-4" />
              </Button>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
