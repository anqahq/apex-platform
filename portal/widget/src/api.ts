interface SendMessageParams {
  apiBase: string
  token: string
  message: string
  conversationId: string | undefined
  sessionId: string | undefined
}

export interface SendMessageResult {
  content: string
  conversation_id: string
  session_id: string
  low_confidence: boolean
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message)
  }
}

export async function sendMessage(params: SendMessageParams): Promise<SendMessageResult> {
  const { apiBase, token, message, conversationId, sessionId } = params

  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    Authorization: `Bearer ${token}`,
  }
  if (sessionId) {
    headers['X-Apex-Session'] = sessionId
  }

  const res = await fetch(`${apiBase}/api/v1/public/chat`, {
    method: 'POST',
    headers,
    body: JSON.stringify({ message, conversation_id: conversationId }),
  })

  if (!res.ok) {
    throw new ApiError(res.status, `HTTP ${res.status}`)
  }

  return res.json()
}

export async function fetchManifest(
  apiBase: string,
  agentId: string,
  token: string,
): Promise<{ name: string } | null> {
  try {
    const res = await fetch(`${apiBase}/api/v1/public/agents/${agentId}/manifest`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!res.ok) return null
    return res.json()
  } catch {
    return null
  }
}
