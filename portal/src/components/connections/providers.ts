import type { Connection } from "@/lib/types/model"

export type ConnectionKind =
  | "openai"
  | "anthropic"
  | "groq"
  | "openrouter"
  | "azure_openai"
  | "ollama"
  | "custom_compatible"

export interface ProviderPreset {
  kind: ConnectionKind
  label: string
  description: string
  /** Shown (read-only unless `urlEditable`) and sent for presets that need it. */
  baseUrl: string
  urlEditable: boolean
  /** Whether the preset URL is sent to the API (otherwise the provider default applies). */
  sendUrl: boolean
  needsKey: boolean
  keyEnvPlaceholder: string
}

export const PROVIDER_PRESETS: ProviderPreset[] = [
  { kind: "openai", label: "OpenAI", description: "GPT models", baseUrl: "https://api.openai.com/v1", urlEditable: false, sendUrl: false, needsKey: true, keyEnvPlaceholder: "OPENAI_API_KEY" },
  { kind: "anthropic", label: "Anthropic", description: "Claude models", baseUrl: "https://api.anthropic.com", urlEditable: false, sendUrl: false, needsKey: true, keyEnvPlaceholder: "ANTHROPIC_API_KEY" },
  { kind: "groq", label: "Groq", description: "Fast open models", baseUrl: "https://api.groq.com/openai/v1", urlEditable: false, sendUrl: false, needsKey: true, keyEnvPlaceholder: "GROQ_API_KEY" },
  { kind: "openrouter", label: "OpenRouter", description: "Many providers, one key", baseUrl: "https://openrouter.ai/api/v1", urlEditable: false, sendUrl: true, needsKey: true, keyEnvPlaceholder: "OPENROUTER_API_KEY" },
  { kind: "azure_openai", label: "Azure OpenAI", description: "Your Azure resource", baseUrl: "", urlEditable: true, sendUrl: true, needsKey: true, keyEnvPlaceholder: "AZURE_OPENAI_API_KEY" },
  { kind: "ollama", label: "Ollama", description: "Local models, no key", baseUrl: "http://localhost:11434/v1", urlEditable: true, sendUrl: true, needsKey: false, keyEnvPlaceholder: "" },
  { kind: "custom_compatible", label: "Other OpenAI-compatible", description: "vLLM, LM Studio, TGI…", baseUrl: "", urlEditable: true, sendUrl: true, needsKey: false, keyEnvPlaceholder: "OPENAI_API_KEY" },
]

export function presetFor(kind: ConnectionKind): ProviderPreset {
  return PROVIDER_PRESETS.find((p) => p.kind === kind) ?? PROVIDER_PRESETS[PROVIDER_PRESETS.length - 1]
}

export function kindFromConnection(c: Pick<Connection, "provider" | "config">): ConnectionKind {
  const p = (c.provider || "").toLowerCase()
  if (p === "openai" || p === "anthropic" || p === "groq" || p === "openrouter" || p === "azure_openai") return p
  if (p === "ollama") return "ollama"
  if (p === "openai_compatible") {
    return (c.config as { source?: string } | null)?.source === "ollama" ? "ollama" : "custom_compatible"
  }
  return "custom_compatible"
}

export function providerLabel(c: Pick<Connection, "provider" | "config">): string {
  return presetFor(kindFromConnection(c)).label
}

/** API `connection_type` / `provider` / `config.source` for a UI provider card. */
export function apiShape(kind: ConnectionKind): {
  connection_type: string
  provider: string
  source?: string
} {
  switch (kind) {
    case "ollama":
      return { connection_type: "openai_compatible", provider: "openai_compatible", source: "ollama" }
    case "custom_compatible":
      return { connection_type: "openai_compatible", provider: "openai_compatible", source: "custom" }
    default:
      return { connection_type: "vendor_api", provider: kind }
  }
}
