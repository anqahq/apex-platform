"use client"

interface ConversationMessage {
  role: string
  content: unknown
  tool_calls?: unknown[]
  name?: string
}

interface ConversationThreadProps {
  messages: ConversationMessage[]
  className?: string
}

function normalizeContent(content: unknown): string {
  if (typeof content === "string") return content
  if (Array.isArray(content)) {
    return content
      .filter((b: unknown) => typeof b === "object" && b !== null && (b as { type?: string }).type === "text")
      .map((b: unknown) => (b as { text: string }).text)
      .join("\n")
  }
  return String(content ?? "")
}

export function ConversationThread({ messages, className }: ConversationThreadProps) {
  if (!messages.length) {
    return <p className="text-sm text-muted-foreground">No messages.</p>
  }
  return (
    <div className={`space-y-3 ${className ?? ""}`}>
      {messages.map((msg, i) => {
        const text = normalizeContent(msg.content)
        if (msg.role === "tool") {
          return (
            <div key={i} className="flex justify-start">
              <span className="text-xs text-muted-foreground bg-muted/50 rounded px-2 py-1">
                Tool result: {text.slice(0, 120)}{text.length > 120 ? "…" : ""}
              </span>
            </div>
          )
        }
        const isUser = msg.role === "user"
        const toolCallNames =
          Array.isArray(msg.tool_calls) && msg.tool_calls.length > 0
            ? msg.tool_calls
                .map((tc: unknown) => {
                  const t = tc as { function?: { name?: string }; name?: string }
                  return t?.function?.name ?? t?.name ?? "tool"
                })
                .join(", ")
            : null
        return (
          <div key={i} className={`flex ${isUser ? "justify-end" : "justify-start"}`}>
            <div
              className={`max-w-[85%] sm:max-w-[70%] rounded-lg px-4 py-2 text-sm break-words whitespace-pre-wrap ${
                isUser ? "bg-primary text-primary-foreground" : "bg-muted"
              }`}
            >
              {toolCallNames && (
                <p className="text-xs opacity-60 mb-1">[called: {toolCallNames}]</p>
              )}
              {text}
            </div>
          </div>
        )
      })}
    </div>
  )
}
