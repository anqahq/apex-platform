export interface ApiKey {
  id: string
  name: string
  key_prefix: string
  scopes: string[]
  last_used_at: string | null
  expires_at: string | null
  revoked_at: string | null
  created_at: string
}

export interface ApiKeyCreate {
  name: string
  scopes: string[]
  expires_at?: string | null
}

export interface ApiKeyCreateResponse extends ApiKey {
  plaintext_key: string
}
