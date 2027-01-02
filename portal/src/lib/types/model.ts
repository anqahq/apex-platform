export interface Connection {
  id: string
  name: string
  connection_type: string
  provider: string
  base_url?: string | null
  auth_type: string
  api_key_env_var?: string | null
  api_key_last4?: string | null
  key_updated_at?: string | null
  key_updated_by?: string | null
  last_used_at?: string | null
  key_status?: "ok" | "rejected" | "unknown" | string
  config?: Record<string, any> | null
  default_model_ref_id?: string | null
  organization_id: string
  created_at: string
  updated_at: string
}

export interface ModelRef {
  id: string
  name: string
  runtime_id: string
  connection_id: string
  connection?: Connection | null
  config?: Record<string, any> | null
  organization_id: string
  created_at: string
  updated_at: string
}

export interface ConnectionCreate {
  name: string
  connection_type: string
  provider: string
  base_url?: string
  auth_type: string
  api_key_env_var?: string
  /** Write-only. Never kept in React Query or storage. */
  api_key?: string
  /** Also creates the ModelRef for this model name. */
  default_model?: string
  config?: Record<string, any>
}

export interface ConnectionTestRequest {
  provider: string
  connection_type?: string
  base_url?: string
  api_key?: string
  api_key_env_var?: string
  api_version?: string
}

export interface ConnectionTestResult {
  ok: boolean
  model_count?: number | null
  error?: string | null
}

export interface ProviderModel {
  id: string
  name?: string | null
}

export interface ModelRefCreate {
  name: string
  runtime_id: string
  connection_id: string
  config?: Record<string, any>
}

