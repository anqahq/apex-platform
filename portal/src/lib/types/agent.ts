// Agent types

export interface ToolInfo {
  id: string
  name: string
  description?: string
  tool_type: string
}

export interface ConnectionInfo {
  id: string
  name: string
  provider: string
  connection_type: string
}

export interface ModelRefInfo {
  id: string
  name: string
  runtime_id: string
  connection: ConnectionInfo
}

export interface PiiConfig {
  input_action: "off" | "redact" | "block"
  output_action: "off" | "redact" | "block"
  categories: string[]
  custom_patterns: string[]
}

export interface GuardrailProviderInfo {
  name: string
  needs_credentials: boolean
}

export interface GuardrailProviderList {
  checks: {
    injection?: GuardrailProviderInfo[]
    toxicity?: GuardrailProviderInfo[]
    confidence?: GuardrailProviderInfo[]
  }
}

export interface GuardrailCheckConfig {
  enabled: boolean
  provider?: string              // "pattern" | "noop" | "lakera" | "perspective" | "llm"
  action?: "block" | "warn"
  threshold?: number
  topics?: string                // for off_topic
}

export interface GuardrailConfig {
  checks?: {
    injection?: GuardrailCheckConfig
    toxicity?: GuardrailCheckConfig
    off_topic?: GuardrailCheckConfig
    confidence?: GuardrailCheckConfig
  }
  max_input_chars?: number
  max_output_chars?: number
}

export interface Agent {
  id: string
  name: string
  description?: string
  model_ref_id: string
  model_ref?: ModelRefInfo | null
  system_message?: string
  max_iterations: number
  temperature?: number
  max_tokens?: number
  config?: Record<string, any>
  is_default?: boolean
  organization_id: string
  tools: ToolInfo[]
  knowledge_base_ids?: string[]
  self_querying_enabled?: boolean
  accepted_mime_types?: string[] | null
  guardrail_config?: GuardrailConfig | null
  pii_config?: PiiConfig | null
  created_at: string
  updated_at: string
}

export interface AgentCreate {
  name: string
  description?: string
  model_ref_id: string
  system_message?: string
  max_iterations?: number
  temperature?: number
  max_tokens?: number
  config?: Record<string, any>
  tool_ids?: string[]
  knowledge_base_ids?: string[]
  self_querying_enabled?: boolean
  accepted_mime_types?: string[] | null
  guardrail_config?: GuardrailConfig | null
}

export interface AgentUpdate {
  name?: string
  description?: string
  model_ref_id?: string
  system_message?: string
  max_iterations?: number
  temperature?: number
  max_tokens?: number
  config?: Record<string, any>
  tool_ids?: string[]
  knowledge_base_ids?: string[]
  self_querying_enabled?: boolean
  accepted_mime_types?: string[] | null
  guardrail_config?: GuardrailConfig | null
  pii_config?: PiiConfig | null
}

export interface Schedule {
  id: string
  agent_id: string
  organization_id: string
  name: string
  cron_expression: string
  trigger_payload: { message?: string; [key: string]: any }
  enabled: boolean
  last_run_at: string | null
  next_run_at: string | null
  created_at: string
  updated_at: string
}

export interface ScheduleCreate {
  name: string
  cron_expression: string
  trigger_payload: { message: string }
  enabled: boolean
}

export interface ScheduleUpdate {
  name?: string
  cron_expression?: string
  trigger_payload?: { message: string }
  enabled?: boolean
}

export interface AgentPublicToken {
  id: string
  agent_id: string
  name: string
  token_prefix: string
  allowed_origins: string[]
  rate_limit_per_min: number | null
  enabled: boolean
  last_used_at: string | null
  revoked_at: string | null
  created_at: string
}

export interface AgentPublicTokenCreateResponse extends AgentPublicToken {
  plaintext_token: string
}

export interface CreatePublicTokenRequest {
  name: string
  allowed_origins: string[]
  rate_limit_per_min?: number | null
}

export interface AgentVersion {
  id: string
  agent_id: string
  version_number: number
  created_by_user_id: string | null
  config: {
    system_message?: string | null
    model_ref_id?: string
    tool_ids?: string[]
    knowledge_base_ids?: string[]
    guardrail_config?: Record<string, any> | null
    pii_config?: Record<string, any> | null
    max_iterations?: number
    temperature?: number | null
    max_tokens?: number | null
    config?: Record<string, any> | null
  }
  note: string | null
  created_at: string
}

export interface AgentConfig {
  system_message?: string
  persona?: string
  tone?: string
  max_iterations?: number
  temperature?: number
}
