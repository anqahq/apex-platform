export interface Webhook {
  id: string
  name: string
  url: string
  events: string[]
  enabled: boolean
  failure_count: number
  last_delivery_at: string | null
  last_failure_at: string | null
  created_at: string
}

export interface WebhookCreateResponse extends Webhook {
  plaintext_secret: string
}

export interface WebhookDelivery {
  id: string
  event: string
  status: string
  attempt_count: number
  response_code: number | null
  delivered_at: string | null
  next_retry_at: string | null
  created_at: string
}

export interface WebhookTestResult {
  status_code: number | null
  response_body: string | null
  latency_ms: number
  delivered: boolean
}

export interface WebhookCreate {
  name: string
  url: string
  events: string[]
}

export interface WebhookUpdate {
  name?: string
  url?: string
  events?: string[]
  enabled?: boolean
}
