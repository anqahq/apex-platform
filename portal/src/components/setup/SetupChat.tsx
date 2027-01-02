"use client"

import { useState } from "react"
import { Loader2, Send } from "lucide-react"
import { apiErrorMessage } from "@/lib/api/connections"
import { chatApi } from "@/lib/api/chat"
import { FIRST_CHAT_KEY } from "@/lib/setup/progress"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { cn } from "@/lib/utils/cn"

type Line = { role: "user" | "assistant"; content: string; error?: boolean }

export function SetupChat({ agentId, onReplied }: { agentId: string; onReplied: () => void }) {
  const [lines, setLines] = useState<Line[]>([])
  const [conversationId] = useState(() => crypto.randomUUID())
  const [input, setInput] = useState("")
  const [sending, setSending] = useState(false)

  const send = async () => {
    const message = input.trim()
    if (!message || sending) return
    setLines((l) => [...l, { role: "user", content: message }])
    setInput("")
    setSending(true)
    try {
      const res = await chatApi.sendMessage(agentId, message, conversationId)
      const content = (res.data as { content?: string }).content ?? ""
      setLines((l) => [...l, { role: "assistant", content }])
      localStorage.setItem(FIRST_CHAT_KEY, "1")
      onReplied()
    } catch (e) {
      setLines((l) => [
        ...l,
        { role: "assistant", content: apiErrorMessage(e, "The agent could not answer."), error: true },
      ])
    } finally {
      setSending(false)
    }
  }

  return (
    <div className="space-y-3">
      <div className="max-h-72 min-h-24 space-y-2 overflow-y-auto rounded-md border p-3 text-sm">
        {lines.length === 0 ? (
          <p className="text-muted-foreground">Say hello to your agent to make sure everything works.</p>
        ) : (
          lines.map((m, i) => (
            <div
              key={i}
              className={cn(
                "whitespace-pre-wrap rounded-md px-3 py-2",
                m.role === "user" ? "ml-8 bg-primary/10" : "mr-8 bg-muted",
                m.error && "text-destructive"
              )}
            >
              {m.content}
            </div>
          ))
        )}
      </div>
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          void send()
        }}
      >
        <Input
          aria-label="Message"
          placeholder="Type a message"
          value={input}
          onChange={(e) => setInput(e.target.value)}
        />
        <Button type="submit" size="icon" disabled={sending || !input.trim()} aria-label="Send message">
          {sending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
        </Button>
      </form>
    </div>
  )
}
