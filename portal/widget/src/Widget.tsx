import React, { useEffect, useRef, useState } from 'react'
import { ApiError, fetchManifest, sendMessage } from './api'

interface Message {
  role: 'user' | 'assistant'
  content: string
  lowConfidence?: boolean
}

interface Props {
  agentId: string
  token: string
  apiBase: string
  welcomeMessage: string
  theme: 'light' | 'dark'
  position: 'bottom-right' | 'bottom-left'
}

export function Widget({ agentId, token, apiBase, welcomeMessage, theme, position }: Props) {
  const [open, setOpen] = useState(false)
  const [messages, setMessages] = useState<Message[]>([])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [agentName, setAgentName] = useState('Chat')
  const conversationId = useRef<string | undefined>(undefined)
  const sessionId = useRef<string | undefined>(undefined)
  const initialized = useRef(false)
  const bottomRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open || initialized.current) return
    initialized.current = true

    if (welcomeMessage) {
      setMessages([{ role: 'assistant', content: welcomeMessage }])
    }
    fetchManifest(apiBase, agentId, token).then((m) => {
      if (m?.name) setAgentName(m.name)
    })
  }, [open])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, loading])

  const handleSend = async () => {
    const text = input.trim()
    if (!text || loading) return
    setInput('')
    setError(null)
    setMessages((prev) => [...prev, { role: 'user', content: text }])
    setLoading(true)

    try {
      const result = await sendMessage({
        apiBase,
        token,
        message: text,
        conversationId: conversationId.current,
        sessionId: sessionId.current,
      })
      conversationId.current = result.conversation_id
      sessionId.current = result.session_id
      setMessages((prev) => [
        ...prev,
        { role: 'assistant', content: result.content, lowConfidence: result.low_confidence },
      ])
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 401) {
          setError('Invalid or revoked token. Please contact the site administrator.')
        } else if (err.status === 403) {
          setError('This widget is not authorised for this domain. Please contact the site administrator.')
        } else {
          setError('Something went wrong. Please try again.')
        }
      } else {
        setError('Could not reach the server. Check your connection and try again.')
      }
    } finally {
      setLoading(false)
    }
  }

  const positionStyle: React.CSSProperties =
    position === 'bottom-right'
      ? { bottom: '20px', right: '20px' }
      : { bottom: '20px', left: '20px' }

  return (
    <div className={`apex-widget${theme === 'dark' ? ' dark' : ''}`} style={positionStyle}>
      {open ? (
        <div className="apex-panel">
          <div className="apex-header">
            <span className="apex-agent-name">{agentName}</span>
            <button className="apex-close" onClick={() => setOpen(false)} aria-label="Close">
              ✕
            </button>
          </div>

          <div className="apex-messages">
            {messages.map((msg, i) => (
              <div key={i} className={`apex-message apex-message--${msg.role}`}>
                {msg.content}
                {msg.lowConfidence && (
                  <span className="apex-low-confidence" title="Low confidence answer">
                    {' '}⚠
                  </span>
                )}
              </div>
            ))}

            {loading && (
              <div className="apex-message apex-message--assistant apex-thinking">
                <span className="apex-dot" />
                <span className="apex-dot" />
                <span className="apex-dot" />
              </div>
            )}

            {error && <div className="apex-error">{error}</div>}
            <div ref={bottomRef} />
          </div>

          <div className="apex-input-row">
            <input
              className="apex-input"
              value={input}
              placeholder="Type a message…"
              disabled={loading}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault()
                  handleSend()
                }
              }}
            />
            <button
              className="apex-send"
              disabled={loading || !input.trim()}
              onClick={handleSend}
              aria-label="Send"
            >
              ➤
            </button>
          </div>
        </div>
      ) : (
        <button className="apex-bubble" onClick={() => setOpen(true)} aria-label="Open chat">
          💬
        </button>
      )}
    </div>
  )
}
