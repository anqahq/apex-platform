"use client"

import React from "react"
import { useRouter, useParams } from "next/navigation"
import { useForm } from "react-hook-form"
import { zodResolver } from "@hookform/resolvers/zod"
import { z } from "zod"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { agentsApi } from "@/lib/api/agents"
import { apiErrorMessage, connectionsApi } from "@/lib/api/connections"
import { modelRefsApi } from "@/lib/api/model-refs"
import { knowledgeApi } from "@/lib/api/knowledge"
import { useToolsList } from "@/lib/hooks/useTools"
import { useAgentStore } from "@/lib/store/agentStore"
import { NeedsPermission } from "@/components/auth/NeedsPermission"
import { usePermissions } from "@/lib/hooks/usePermissions"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card"
import { ArrowLeft, CheckCircle2, Loader2 } from "lucide-react"
import Link from "next/link"
import { Combobox } from "@/components/ui/combobox"
import type { AgentUpdate, GuardrailConfig, PiiConfig } from "@/lib/types/agent"
import { useEffect } from "react"
import type { Connection, ModelRef } from "@/lib/types/model"
import type { KnowledgeBase } from "@/lib/types/knowledge"
import { FeatureGate } from "@/components/features/FeatureGate"
import { SchedulesCard } from "@/components/agents/SchedulesCard"
import { EmbedTokensCard } from "@/components/agents/EmbedTokensCard"
import { VersionHistoryDrawer } from "@/components/agents/VersionHistoryDrawer"
import { DraftBanner } from "@/components/agents/DraftBanner"
import { agentDraftsApi, type AgentDraftInput } from "@/lib/api/improvements"

const MIME_OPTIONS = [
  { value: "image/jpeg", label: "JPEG images" },
  { value: "image/png", label: "PNG images" },
  { value: "image/webp", label: "WebP images" },
  { value: "image/gif", label: "GIF images" },
  { value: "application/pdf", label: "PDF documents" },
]

const agentSchema = z.object({
  name: z.string().min(1, "Name is required").max(255, "Name must be less than 255 characters"),
  description: z.string().optional(),
  system_message: z.string().optional(),
  max_iterations: z.number().min(1, "Number must be greater than or equal to 1").max(50, "Number must be less than or equal to 50").optional(),
  temperature: z.number().min(0, "Number must be greater than or equal to 0").max(2, "Number must be less than or equal to 2").optional(),
  max_tokens: z.number().min(1, "Number must be greater than or equal to 1").optional(),
  connection_id: z.string().min(1, "Please select a connection"),
  model_ref_id: z.string().min(1, "Please select a model"),
  tool_ids: z.array(z.string()).optional(),
  knowledge_base_ids: z.array(z.string()).optional(),
  self_querying_enabled: z.boolean().optional(),
  accepts_attachments: z.boolean().optional(),
  accepted_mime_types: z.array(z.string()).optional(),
  guardrail_prompt_injection_enabled: z.boolean().optional(),
  guardrail_prompt_injection_action: z.enum(["block", "warn"]).optional(),
  guardrail_injection_provider: z.string().optional(),
  guardrail_toxicity_enabled: z.boolean().optional(),
  guardrail_toxicity_action: z.enum(["block", "warn"]).optional(),
  guardrail_toxicity_provider: z.string().optional(),
  guardrail_off_topic_enabled: z.boolean().optional(),
  guardrail_off_topic_topics: z.string().optional(),
  guardrail_max_input_chars: z.number().min(100).max(50000).optional(),
  guardrail_max_output_chars: z.number().min(100).max(100000).optional(),
  guardrail_confidence_signal_enabled: z.boolean().optional(),
  guardrail_confidence_provider: z.string().optional(),
  pii_input_action: z.enum(["off", "redact", "block"]).optional(),
  pii_output_action: z.enum(["off", "redact", "block"]).optional(),
  pii_categories: z.array(z.string()).optional(),
  pii_custom_patterns_text: z.string().optional(),
})

type AgentFormData = z.infer<typeof agentSchema>

function draftFromUpdate(update: AgentUpdate): AgentDraftInput {
  const { config: _config, ...fields } = update
  const defined = Object.fromEntries(Object.entries(fields).filter(([, v]) => v !== undefined))
  return { ...defined, model_ref_id: update.model_ref_id ?? "" } as AgentDraftInput
}

function transformFormDataToApi(data: AgentFormData): AgentUpdate {
  const result: AgentUpdate = {
    name: String(data.name).trim(),
    model_ref_id: data.model_ref_id,
    max_iterations: data.max_iterations || 10,
  }

  // Add optional fields only if they have values
  if (data.description?.trim()) result.description = data.description.trim()
  if (data.system_message?.trim()) result.system_message = data.system_message.trim()
  if (data.temperature !== undefined && data.temperature !== null) result.temperature = data.temperature
  if (data.max_tokens !== undefined && data.max_tokens !== null) result.max_tokens = data.max_tokens
  if (data.tool_ids !== undefined) result.tool_ids = data.tool_ids
  if (data.knowledge_base_ids !== undefined) result.knowledge_base_ids = data.knowledge_base_ids
  result.self_querying_enabled = data.self_querying_enabled ?? false
  result.accepted_mime_types = data.accepts_attachments ? (data.accepted_mime_types ?? []) : null

  result.guardrail_config = {
    checks: {
      injection: {
        enabled: data.guardrail_prompt_injection_enabled ?? true,
        provider: data.guardrail_injection_provider ?? "pattern",
        action: data.guardrail_prompt_injection_action ?? "block",
      },
      toxicity: {
        enabled: data.guardrail_toxicity_enabled ?? false,
        provider: data.guardrail_toxicity_provider ?? "pattern",
        action: data.guardrail_toxicity_action ?? "block",
      },
      off_topic: {
        enabled: data.guardrail_off_topic_enabled ?? false,
        provider: "llm",
        topics: data.guardrail_off_topic_topics ?? "",
      },
      confidence: {
        enabled: data.guardrail_confidence_signal_enabled ?? true,
        provider: data.guardrail_confidence_provider ?? "pattern",
      },
    },
    max_input_chars: data.guardrail_max_input_chars ?? 4000,
    max_output_chars: data.guardrail_max_output_chars ?? 8000,
  }

  const customPatterns = (data.pii_custom_patterns_text ?? "")
    .split("\n")
    .map((p) => p.trim())
    .filter(Boolean)

  result.pii_config = {
    input_action: data.pii_input_action ?? "off",
    output_action: data.pii_output_action ?? "off",
    categories: data.pii_categories ?? [],
    custom_patterns: customPatterns,
  } as PiiConfig

  return result
}

const PROVIDER_LABELS: Record<string, string> = {
  pattern: "Pattern matching (built-in)",
  noop: "Pass-through",
  lakera: "Lakera Guard",
  perspective: "Google Perspective",
}

function Toggle({ checked, onChange }: { checked: boolean; onChange: () => void }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      onClick={onChange}
      className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${checked ? "bg-primary" : "bg-input"}`}
    >
      <span className={`inline-block h-4 w-4 transform rounded-full bg-background transition-transform ${checked ? "translate-x-6" : "translate-x-1"}`} />
    </button>
  )
}

function GuardrailCheck({
  label,
  description,
  enabled,
  onToggle,
  children,
}: {
  label: string
  description: string
  enabled: boolean
  onToggle: () => void
  children?: React.ReactNode
}) {
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <div>
          <p className="text-sm font-medium">{label}</p>
          <p className="text-xs text-muted-foreground mt-0.5">{description}</p>
        </div>
        <Toggle checked={enabled} onChange={onToggle} />
      </div>
      {enabled && children && <div className="pl-1 space-y-2">{children}</div>}
    </div>
  )
}

function ActionSelector({
  value,
  onChange,
}: {
  value: string
  onChange: (v: string) => void
}) {
  return (
    <div className="flex items-center gap-3">
      <p className="text-xs text-muted-foreground shrink-0">Action:</p>
      <div className="flex gap-2">
        {(["block", "warn"] as const).map((opt) => (
          <button
            key={opt}
            type="button"
            onClick={() => onChange(opt)}
            className={`rounded-full px-3 py-1 text-xs font-medium border transition-colors ${value === opt ? "bg-primary text-primary-foreground border-primary" : "border-input text-muted-foreground hover:bg-muted"}`}
          >
            {opt === "block" ? "Block message" : "Log only"}
          </button>
        ))}
      </div>
    </div>
  )
}

function ProviderSelector({
  checkType,
  value,
  onChange,
  providers,
}: {
  checkType: string
  value: string
  onChange: (v: string) => void
  providers?: { name: string; needs_credentials: boolean }[]
}) {
  if (!providers || providers.length <= 1) {
    const label = PROVIDER_LABELS[value] ?? value
    return (
      <p className="text-xs text-muted-foreground">
        Provider: {label}
        {providers?.length === 0 && " (none registered)"}
      </p>
    )
  }

  const selected = providers.find((p) => p.name === value)

  return (
    <div className="space-y-1">
      <div className="flex items-center gap-3">
        <p className="text-xs text-muted-foreground shrink-0">Provider:</p>
        <select
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className="text-xs rounded-md border border-input bg-background px-2 py-1 focus:outline-none focus:ring-2 focus:ring-ring"
        >
          {providers.map((p) => (
            <option key={p.name} value={p.name}>
              {PROVIDER_LABELS[p.name] ?? p.name}
            </option>
          ))}
        </select>
      </div>
      {selected?.needs_credentials && (
        <p className="text-xs text-amber-600">
          Requires a guardrail connection of type &quot;{value}&quot; to be configured in Connections.
        </p>
      )}
    </div>
  )
}

export default function EditAgentPage() {
  const router = useRouter()
  const params = useParams()
  const agentId = params.id as string
  const queryClient = useQueryClient()
  const { setSelectedAgent } = useAgentStore()
  const canEdit = usePermissions().hasPermission("agents:edit")

  // Fetch agent data
  const { data: agent, isLoading: isLoadingAgent, error: agentError } = useQuery({
    queryKey: ["agent", agentId],
    queryFn: async () => {
      const response = await agentsApi.get(agentId)
      return response.data
    },
    enabled: !!agentId,
  })

  const { data: connections, isLoading: isLoadingConnections } = useQuery({
    queryKey: ["connections"],
    queryFn: async () => {
      const res = await connectionsApi.list()
      return res.data as Connection[]
    },
  })

  const { data: modelRefs, isLoading: isLoadingModelRefs } = useQuery({
    queryKey: ["model-refs"],
    queryFn: async () => {
      const res = await modelRefsApi.list()
      return res.data as ModelRef[]
    },
  })

  const canViewTools = usePermissions().hasPermission("tools:view")
  const { data: toolsList = [], isLoading: isLoadingTools } = useToolsList(undefined, canViewTools)

  const { data: knowledgeBases = [] } = useQuery({
    queryKey: ["knowledge-bases"],
    queryFn: async () => {
      const res = await knowledgeApi.listKnowledgeBases()
      return res.data as KnowledgeBase[]
    },
  })

  const { data: guardrailProviders } = useQuery({
    queryKey: ["guardrail-providers"],
    queryFn: async () => {
      const res = await agentsApi.listGuardrailProviders()
      return res.data
    },
    staleTime: Infinity,
  })

  const {
    register,
    handleSubmit,
    watch,
    setValue,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<AgentFormData>({
    resolver: zodResolver(agentSchema),
    defaultValues: {
      name: "",
      description: "",
      system_message: "",
      max_iterations: 10,
      connection_id: "",
      model_ref_id: "",
      tool_ids: [],
      knowledge_base_ids: [],
      self_querying_enabled: false,
      accepts_attachments: false,
      accepted_mime_types: ["image/jpeg", "image/png", "image/webp", "image/gif"],
      guardrail_prompt_injection_enabled: true,
      guardrail_prompt_injection_action: "block",
      guardrail_injection_provider: "pattern",
      guardrail_toxicity_enabled: false,
      guardrail_toxicity_action: "block",
      guardrail_toxicity_provider: "pattern",
      guardrail_off_topic_enabled: false,
      guardrail_off_topic_topics: "",
      guardrail_max_input_chars: 4000,
      guardrail_max_output_chars: 8000,
      guardrail_confidence_signal_enabled: true,
      guardrail_confidence_provider: "pattern",
      pii_input_action: "off",
      pii_output_action: "off",
      pii_categories: [],
      pii_custom_patterns_text: "",
    },
  })

  // Pre-populate form when agent data loads
  useEffect(() => {
    if (agent) {
      const connectionId = agent.model_ref?.connection?.id || ""
      const toolIds = agent.tools?.map((t) => t.id) ?? []
      const existingMimes = agent.accepted_mime_types ?? []
      reset({
        name: agent.name || "",
        description: agent.description || "",
        system_message: agent.system_message || "",
        max_iterations: agent.max_iterations || 10,
        temperature: agent.temperature,
        max_tokens: agent.max_tokens,
        connection_id: connectionId,
        model_ref_id: agent.model_ref_id || "",
        tool_ids: toolIds,
        knowledge_base_ids: agent.knowledge_base_ids ?? [],
        self_querying_enabled: agent.self_querying_enabled ?? false,
        accepts_attachments: existingMimes.length > 0,
        accepted_mime_types: existingMimes.length > 0 ? existingMimes : ["image/jpeg", "image/png", "image/webp", "image/gif"],
        guardrail_prompt_injection_enabled: agent.guardrail_config?.checks?.injection?.enabled ?? true,
        guardrail_prompt_injection_action: agent.guardrail_config?.checks?.injection?.action ?? "block",
        guardrail_injection_provider: agent.guardrail_config?.checks?.injection?.provider ?? "pattern",
        guardrail_toxicity_enabled: agent.guardrail_config?.checks?.toxicity?.enabled ?? false,
        guardrail_toxicity_action: agent.guardrail_config?.checks?.toxicity?.action ?? "block",
        guardrail_toxicity_provider: agent.guardrail_config?.checks?.toxicity?.provider ?? "pattern",
        guardrail_off_topic_enabled: agent.guardrail_config?.checks?.off_topic?.enabled ?? false,
        guardrail_off_topic_topics: agent.guardrail_config?.checks?.off_topic?.topics ?? "",
        guardrail_max_input_chars: agent.guardrail_config?.max_input_chars ?? 4000,
        guardrail_max_output_chars: agent.guardrail_config?.max_output_chars ?? 8000,
        guardrail_confidence_signal_enabled: agent.guardrail_config?.checks?.confidence?.enabled ?? true,
        guardrail_confidence_provider: agent.guardrail_config?.checks?.confidence?.provider ?? "pattern",
        pii_input_action: (agent.pii_config?.input_action as "off" | "redact" | "block") ?? "off",
        pii_output_action: (agent.pii_config?.output_action as "off" | "redact" | "block") ?? "off",
        pii_categories: agent.pii_config?.categories ?? [],
        pii_custom_patterns_text: (agent.pii_config?.custom_patterns ?? []).join("\n"),
      })
    }
  }, [agent, reset])

  const selectedConnectionId = watch("connection_id")
  const selectedModelRefId = watch("model_ref_id")
  const selectedToolIds = watch("tool_ids") ?? []
  const selectedKbIds = watch("knowledge_base_ids") ?? []
  const selfQueryingEnabled = watch("self_querying_enabled") ?? false
  const acceptsAttachments = watch("accepts_attachments") ?? false
  const selectedMimeTypes = watch("accepted_mime_types") ?? []
  const guardrailInjectionEnabled = watch("guardrail_prompt_injection_enabled") ?? true
  const guardrailInjectionAction = watch("guardrail_prompt_injection_action") ?? "block"
  const guardrailInjectionProvider = watch("guardrail_injection_provider") ?? "pattern"
  const guardrailToxicityEnabled = watch("guardrail_toxicity_enabled") ?? false
  const guardrailToxicityAction = watch("guardrail_toxicity_action") ?? "block"
  const guardrailToxicityProvider = watch("guardrail_toxicity_provider") ?? "pattern"
  const guardrailOffTopicEnabled = watch("guardrail_off_topic_enabled") ?? false
  const guardrailConfidenceEnabled = watch("guardrail_confidence_signal_enabled") ?? true
  const guardrailConfidenceProvider = watch("guardrail_confidence_provider") ?? "pattern"
  const piiInputAction = watch("pii_input_action") ?? "off"
  const piiOutputAction = watch("pii_output_action") ?? "off"
  const piiCategories = watch("pii_categories") ?? []

  const connectionOptions = (connections || []).map((c) => ({
    value: c.id,
    label: c.name,
    description: `${c.connection_type} • ${c.provider}${c.base_url ? ` • ${c.base_url}` : ""}`,
  }))

  const filteredModelRefs = (modelRefs || []).filter((mr) =>
    selectedConnectionId ? mr.connection_id === selectedConnectionId : false
  )

  const modelRefOptions = filteredModelRefs.map((mr) => ({
    value: mr.id,
    label: mr.name,
    description: `runtime_id: ${mr.runtime_id}`,
  }))

  const updateAgentMutation = useMutation({
    mutationFn: async (apiData: AgentUpdate) => {
      const response = await agentsApi.update(agentId, apiData)
      return response.data
    },
    onSuccess: (updatedAgent) => {
      // Invalidate queries to refetch
      queryClient.invalidateQueries({ queryKey: ["agents"] })
      queryClient.invalidateQueries({ queryKey: ["agent", agentId] })

      // Update selected agent if it's the one being edited
      setSelectedAgent(updatedAgent)

      // Redirect to agents page
      router.push("/agents")
    },
    onError: (error: any) => {
      console.error("Failed to update agent:", error)
      // You can add toast notification here
    },
  })

  const setDefaultMutation = useMutation({
    mutationFn: () => agentsApi.setDefault(agentId).then((r) => r.data),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ["agents"] })
      queryClient.invalidateQueries({ queryKey: ["agent", agentId] })
      queryClient.invalidateQueries({ queryKey: ["default-agent"] })
      setSelectedAgent(updated)
    },
  })

  const { hasPermission } = usePermissions()
  const saveDraftMutation = useMutation({
    mutationFn: (data: AgentFormData) =>
      agentDraftsApi.put(agentId, draftFromUpdate(transformFormDataToApi(data))),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["agent-draft", agentId] })
    },
  })

  const onSubmit = async (data: AgentFormData) => {
    // Ensure transformation happens before sending
    const transformedData = transformFormDataToApi(data)
    await updateAgentMutation.mutateAsync(transformedData)
  }

  if (isLoadingAgent) {
    return (
      <div className="flex items-center justify-center min-h-[400px]">
        <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
      </div>
    )
  }

  if (!canEdit) {
    return (
      <div className="space-y-6">
        <div className="flex items-center gap-4">
          <Link href="/agents">
            <Button variant="ghost" size="icon">
              <ArrowLeft className="h-4 w-4" />
            </Button>
          </Link>
          <h1 className="text-3xl font-bold">Edit Agent</h1>
        </div>
        <Card>
          <CardContent className="pt-6">
            <p className="text-muted-foreground">
              You do not have permission to edit agents. Ask an admin for the agent editor role.
            </p>
          </CardContent>
        </Card>
      </div>
    )
  }

  if (agentError || !agent) {
    return (
      <div className="space-y-6">
        <div className="flex items-center gap-4">
          <Link href="/agents">
            <Button variant="ghost" size="icon">
              <ArrowLeft className="h-4 w-4" />
            </Button>
          </Link>
          <div>
            <h1 className="text-3xl font-bold">Edit Agent</h1>
          </div>
        </div>
        <Card>
          <CardContent className="pt-6">
            <p className="text-destructive">
              Failed to load agent. Please try again.
            </p>
          </CardContent>
        </Card>
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-4">
        <Link href="/agents">
          <Button variant="ghost" size="icon">
            <ArrowLeft className="h-4 w-4" />
          </Button>
        </Link>
        <div className="flex-1">
          <h1 className="text-3xl font-bold">Edit Agent</h1>
          <p className="text-muted-foreground">
            Update your AI agent configuration
          </p>
        </div>
        <VersionHistoryDrawer agentId={agentId} />
      </div>

      <DraftBanner agentId={agentId} />

      <Card className="max-w-2xl">
        <CardHeader>
          <CardTitle>Agent Details</CardTitle>
          <CardDescription>
            Update the information for your agent
          </CardDescription>
        </CardHeader>
        <form onSubmit={handleSubmit(onSubmit)}>
          <CardContent className="space-y-6">
            {/* Model Selection */}
            <div className="space-y-2">
              <Label htmlFor="connection_id">
                Connection <span className="text-destructive">*</span>
              </Label>
              <Combobox
                options={connectionOptions}
                value={selectedConnectionId}
                onValueChange={(value) => {
                  setValue("connection_id", value, { shouldValidate: true })
                  setValue("model_ref_id", "", { shouldValidate: true })
                }}
                placeholder={isLoadingConnections ? "Loading connections..." : "Select a connection..."}
                searchPlaceholder="Type to search connections..."
                emptyText="No connections found."
              />
              {errors.connection_id && (
                <p className="text-sm text-destructive">{errors.connection_id.message}</p>
              )}
              <p className="text-xs text-muted-foreground">
                Pick where your model is hosted (vendor API or self-hosted endpoint)
              </p>
            </div>

            {/* Model Selection */}
            <div className="space-y-2">
              <Label htmlFor="model_ref_id">
                Model <span className="text-destructive">*</span>
              </Label>
              <Combobox
                options={modelRefOptions}
                value={selectedModelRefId}
                onValueChange={(value) => setValue("model_ref_id", value, { shouldValidate: true })}
                placeholder={
                  !selectedConnectionId
                    ? "Select a connection first..."
                    : isLoadingModelRefs
                      ? "Loading models..."
                      : "Select a model..."
                }
                searchPlaceholder="Type to search models..."
                emptyText={selectedConnectionId ? "No models for this connection." : "Select a connection first."}
              />
              {errors.model_ref_id && (
                <p className="text-sm text-destructive">{errors.model_ref_id.message}</p>
              )}
              <p className="text-xs text-muted-foreground">
                Choose the model reference to power this agent
              </p>
            </div>

            {/* Name */}
            <div className="space-y-2">
              <Label htmlFor="name">
                Name <span className="text-destructive">*</span>
              </Label>
              <Input
                id="name"
                placeholder="e.g., Customer Support Bot"
                {...register("name")}
                aria-invalid={errors.name ? "true" : "false"}
              />
              {errors.name && (
                <p className="text-sm text-destructive">{errors.name.message}</p>
              )}
              {updateAgentMutation.isError && (
                <p className="text-sm text-destructive" role="alert">
                  {apiErrorMessage(updateAgentMutation.error, "Failed to update agent")}
                </p>
              )}
            </div>

            {/* Description */}
            <div className="space-y-2">
              <Label htmlFor="description">Description</Label>
              <Textarea
                id="description"
                placeholder="Brief description of what this agent does..."
                rows={3}
                {...register("description")}
              />
              {errors.description && (
                <p className="text-sm text-destructive">{errors.description.message}</p>
              )}
            </div>

            {/* System Message */}
            <div className="space-y-2">
              <Label htmlFor="system_message">System Message</Label>
              <Textarea
                id="system_message"
                placeholder="Core instructions and behavior for the agent..."
                rows={5}
                {...register("system_message")}
              />
              <p className="text-xs text-muted-foreground">
                Define the agent&apos;s core behavior and instructions
              </p>
              {errors.system_message && (
                <p className="text-sm text-destructive">{errors.system_message.message}</p>
              )}
            </div>

            {/* Max Iterations */}
            <div className="space-y-2">
              <Label htmlFor="max_iterations">Max Iterations</Label>
              <Input
                id="max_iterations"
                type="number"
                min={1}
                max={50}
                placeholder="10"
                {...register("max_iterations", { valueAsNumber: true })}
              />
              <p className="text-xs text-muted-foreground">
                Maximum number of tool-calling iterations (1-50)
              </p>
              {errors.max_iterations && (
                <p className="text-sm text-destructive">{errors.max_iterations.message}</p>
              )}
            </div>

            {/* Temperature */}
            <div className="space-y-2">
              <Label htmlFor="temperature">Temperature</Label>
              <Input
                id="temperature"
                type="number"
                step="0.1"
                min={0}
                max={2}
                placeholder="0.7"
                {...register("temperature", { valueAsNumber: true })}
              />
              <p className="text-xs text-muted-foreground">
                Model temperature (0.0-2.0). Higher values make output more random.
              </p>
              {errors.temperature && (
                <p className="text-sm text-destructive">{errors.temperature.message}</p>
              )}
            </div>

            {/* Max Tokens */}
            <div className="space-y-2">
              <Label htmlFor="max_tokens">Max Tokens</Label>
              <Input
                id="max_tokens"
                type="number"
                min={1}
                placeholder="2048"
                {...register("max_tokens", { valueAsNumber: true })}
              />
              <p className="text-xs text-muted-foreground">
                Maximum tokens in the response (optional)
              </p>
              {errors.max_tokens && (
                <p className="text-sm text-destructive">{errors.max_tokens.message}</p>
              )}
            </div>

            {/* Attachments */}
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <div>
                  <Label>File Attachments</Label>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    Allow end users to attach files in chat for this agent to analyze.{" "}
                    <span className="font-medium">Requires a vision-capable model</span>{" "}
                    (e.g. gpt-4o, claude-3-sonnet or newer).
                  </p>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={acceptsAttachments}
                  onClick={() => setValue("accepts_attachments", !acceptsAttachments)}
                  className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${
                    acceptsAttachments ? "bg-primary" : "bg-input"
                  }`}
                >
                  <span
                    className={`inline-block h-4 w-4 transform rounded-full bg-background transition-transform ${
                      acceptsAttachments ? "translate-x-6" : "translate-x-1"
                    }`}
                  />
                </button>
              </div>
              {acceptsAttachments && (
                <div className="rounded-md border p-3 space-y-2">
                  <p className="text-xs text-muted-foreground">Accepted file types:</p>
                  {MIME_OPTIONS.map((opt) => (
                    <label key={opt.value} className="flex items-center gap-2 cursor-pointer hover:bg-muted/50 rounded p-1.5 -mx-1.5">
                      <input
                        type="checkbox"
                        checked={selectedMimeTypes.includes(opt.value)}
                        onChange={() => {
                          const next = selectedMimeTypes.includes(opt.value)
                            ? selectedMimeTypes.filter((m) => m !== opt.value)
                            : [...selectedMimeTypes, opt.value]
                          setValue("accepted_mime_types", next)
                        }}
                        className="h-4 w-4 rounded border-input"
                      />
                      <span className="text-sm">{opt.label}</span>
                    </label>
                  ))}
                </div>
              )}
            </div>

            {/* Knowledge Bases */}
            <div className="space-y-2">
              <Label>Knowledge Bases</Label>
              <p className="text-xs text-muted-foreground">
                Select one or more knowledge bases. With multiple selected, chat uses one search across all of them
                (top matches are merged). A single KB still uses one search tool.
              </p>
              {knowledgeBases.length === 0 ? (
                <p className="text-sm text-muted-foreground">
                  No knowledge bases yet. Create one from the Knowledge page.
                </p>
              ) : (
                <div className="rounded-md border p-3 space-y-2 max-h-[200px] overflow-auto">
                  {knowledgeBases.map((kb) => (
                    <label key={kb.id} className="flex items-start gap-2 cursor-pointer hover:bg-muted/50 rounded p-2 -m-2">
                      <input
                        type="checkbox"
                        checked={selectedKbIds.includes(kb.id)}
                        onChange={() => {
                          const next = selectedKbIds.includes(kb.id)
                            ? selectedKbIds.filter((id) => id !== kb.id)
                            : [...selectedKbIds, kb.id]
                          setValue("knowledge_base_ids", next, { shouldValidate: true })
                        }}
                        className="mt-1 h-4 w-4 rounded border-input"
                      />
                      <div className="flex-1 min-w-0">
                        <span className="font-medium text-sm">{kb.name}</span>
                        {kb.description && (
                          <p className="text-xs text-muted-foreground mt-0.5 truncate">{kb.description}</p>
                        )}
                      </div>
                    </label>
                  ))}
                </div>
              )}
            </div>

            {/* Self-querying toggle — only shown when a KB is attached */}
            {selectedKbIds.length > 0 && (
              <div className="flex items-center justify-between rounded-md border p-3">
                <div>
                  <p className="text-sm font-medium">Metadata-aware retrieval</p>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    Extracts filters from the query (e.g. department, year) before vector search for more precise results.
                  </p>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={selfQueryingEnabled}
                  onClick={() => setValue("self_querying_enabled", !selfQueryingEnabled)}
                  className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${
                    selfQueryingEnabled ? "bg-primary" : "bg-input"
                  }`}
                >
                  <span
                    className={`inline-block h-4 w-4 transform rounded-full bg-background transition-transform ${
                      selfQueryingEnabled ? "translate-x-6" : "translate-x-1"
                    }`}
                  />
                </button>
              </div>
            )}

            {/* Tools */}
            <div className="space-y-2">
              <Label>Tools</Label>
              <p className="text-xs text-muted-foreground">
                Attach tools this agent can use (e.g. RAG search). Create tools from the Tools page.
              </p>
              {!canViewTools ? (
                <NeedsPermission permission="tools:view" what="change this agent's tools" />
              ) : isLoadingTools ? (
                <p className="text-sm text-muted-foreground">Loading tools...</p>
              ) : toolsList.length === 0 ? (
                <p className="text-sm text-muted-foreground">
                  No tools yet. Create tools from the Tools page first.
                </p>
              ) : (
                <div className="rounded-md border p-3 space-y-2 max-h-[200px] overflow-auto">
                  {toolsList.map((tool) => (
                    <label
                      key={tool.id}
                      className="flex items-start gap-2 cursor-pointer hover:bg-muted/50 rounded p-2 -m-2"
                    >
                      <input
                        type="checkbox"
                        checked={selectedToolIds.includes(tool.id)}
                        onChange={() => {
                          const next = selectedToolIds.includes(tool.id)
                            ? selectedToolIds.filter((id) => id !== tool.id)
                            : [...selectedToolIds, tool.id]
                          setValue("tool_ids", next, { shouldValidate: true })
                        }}
                        className="mt-1 h-4 w-4 rounded border-input"
                      />
                      <div className="flex-1 min-w-0">
                        <span className="font-medium text-sm">{tool.name}</span>
                        <span className="text-xs text-muted-foreground ml-1 capitalize">
                          ({tool.tool_type})
                        </span>
                        {tool.description && (
                          <p className="text-xs text-muted-foreground mt-0.5 truncate">
                            {tool.description}
                          </p>
                        )}
                      </div>
                    </label>
                  ))}
                </div>
              )}
            </div>
          </CardContent>
          <CardFooter className="flex justify-between">
            <Button
              type="button"
              variant="outline"
              onClick={() => router.back()}
            >
              Cancel
            </Button>
            <div className="flex gap-2">
            {hasPermission("agents:edit") && (
              <Button
                type="button"
                variant="outline"
                disabled={saveDraftMutation.isPending}
                onClick={handleSubmit((data) => saveDraftMutation.mutateAsync(data).then(() => undefined))}
              >
                {saveDraftMutation.isPending ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : saveDraftMutation.isSuccess ? (
                  "Draft saved"
                ) : (
                  "Save as draft"
                )}
              </Button>
            )}
            <Button type="submit" disabled={isSubmitting || updateAgentMutation.isPending}>
              {isSubmitting || updateAgentMutation.isPending ? (
                <>
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                  Updating...
                </>
              ) : (
                "Update Agent"
              )}
            </Button>
            </div>
          </CardFooter>
        </form>
      </Card>

      <Card className="max-w-2xl">
        <CardHeader>
          <CardTitle>Guardrails</CardTitle>
          <CardDescription>
            Safety checks applied to every message sent to and from this agent.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-6">
          {/* Prompt injection */}
          <GuardrailCheck
            label="Prompt injection detection"
            description="Block messages that try to override the agent's instructions."
            enabled={guardrailInjectionEnabled}
            onToggle={() => setValue("guardrail_prompt_injection_enabled", !guardrailInjectionEnabled)}
          >
            <ActionSelector
              value={guardrailInjectionAction}
              onChange={(v) => setValue("guardrail_prompt_injection_action", v as "block" | "warn")}
            />
            <ProviderSelector
              checkType="injection"
              value={guardrailInjectionProvider}
              onChange={(v) => setValue("guardrail_injection_provider", v)}
              providers={guardrailProviders?.checks?.injection}
            />
          </GuardrailCheck>

          {/* Toxicity */}
          <GuardrailCheck
            label="Toxicity detection"
            description="Block or flag harmful language in user messages."
            enabled={guardrailToxicityEnabled}
            onToggle={() => setValue("guardrail_toxicity_enabled", !guardrailToxicityEnabled)}
          >
            <ActionSelector
              value={guardrailToxicityAction}
              onChange={(v) => setValue("guardrail_toxicity_action", v as "block" | "warn")}
            />
            <ProviderSelector
              checkType="toxicity"
              value={guardrailToxicityProvider}
              onChange={(v) => setValue("guardrail_toxicity_provider", v)}
              providers={guardrailProviders?.checks?.toxicity}
            />
          </GuardrailCheck>

          {/* Off-topic */}
          <GuardrailCheck
            label="Off-topic detection"
            description="Use an LLM call to classify whether the message is relevant to this agent's purpose."
            enabled={guardrailOffTopicEnabled}
            onToggle={() => setValue("guardrail_off_topic_enabled", !guardrailOffTopicEnabled)}
          >
            <div className="space-y-1.5">
              <p className="text-xs text-muted-foreground">Describe what this agent is allowed to discuss:</p>
              <textarea
                rows={2}
                placeholder="e.g. HR policy questions, employee benefits, PTO requests"
                className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring resize-none"
                {...register("guardrail_off_topic_topics")}
              />
              <p className="text-xs text-muted-foreground">Provider: LLM-based (uses this agent&apos;s model)</p>
            </div>
          </GuardrailCheck>

          {/* Max input length */}
          <div className="space-y-1.5">
            <Label htmlFor="guardrail_max_input_chars">Max input length (characters)</Label>
            <Input
              id="guardrail_max_input_chars"
              type="number"
              min={100}
              max={50000}
              {...register("guardrail_max_input_chars", { valueAsNumber: true })}
            />
            <p className="text-xs text-muted-foreground">Messages longer than this are rejected with a 400 error.</p>
          </div>

          {/* Max output length */}
          <div className="space-y-1.5">
            <Label htmlFor="guardrail_max_output_chars">Max output length (characters)</Label>
            <Input
              id="guardrail_max_output_chars"
              type="number"
              min={100}
              max={100000}
              {...register("guardrail_max_output_chars", { valueAsNumber: true })}
            />
            <p className="text-xs text-muted-foreground">Responses longer than this are truncated before being returned.</p>
          </div>

          {/* Confidence signal */}
          <GuardrailCheck
            label="Low-confidence signal"
            description={'Flag responses that contain uncertainty phrases ("I\'m not sure", "I don\'t know"…) so the UI can show a warning.'}
            enabled={guardrailConfidenceEnabled}
            onToggle={() => setValue("guardrail_confidence_signal_enabled", !guardrailConfidenceEnabled)}
          >
            <ProviderSelector
              checkType="confidence"
              value={guardrailConfidenceProvider}
              onChange={(v) => setValue("guardrail_confidence_provider", v)}
              providers={guardrailProviders?.checks?.confidence}
            />
          </GuardrailCheck>
        </CardContent>
      </Card>

      <Card className="max-w-2xl">
        <CardHeader>
          <CardTitle>PII / Privacy</CardTitle>
          <CardDescription>
            Detect and redact personal information in messages sent to and from this agent.
            Name and address detection uses an LLM call (adds latency).
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-6">
          {/* Input action */}
          <div className="space-y-2">
            <p className="text-sm font-medium">Input action (user messages)</p>
            <p className="text-xs text-muted-foreground">What to do when PII is detected in the user&apos;s message.</p>
            <div className="flex gap-2 flex-wrap">
              {(["off", "redact", "block"] as const).map((opt) => (
                <button
                  key={opt}
                  type="button"
                  onClick={() => setValue("pii_input_action", opt)}
                  className={`rounded-full px-3 py-1 text-xs font-medium border transition-colors capitalize ${piiInputAction === opt ? "bg-primary text-primary-foreground border-primary" : "border-input text-muted-foreground hover:bg-muted"}`}
                >
                  {opt === "off" ? "Off" : opt === "redact" ? "Redact" : "Block"}
                </button>
              ))}
            </div>
          </div>

          {/* Output action */}
          <div className="space-y-2">
            <p className="text-sm font-medium">Output action (assistant responses)</p>
            <p className="text-xs text-muted-foreground">What to do when PII is detected in the agent&apos;s response.</p>
            <div className="flex gap-2 flex-wrap">
              {(["off", "redact", "block"] as const).map((opt) => (
                <button
                  key={opt}
                  type="button"
                  onClick={() => setValue("pii_output_action", opt)}
                  className={`rounded-full px-3 py-1 text-xs font-medium border transition-colors capitalize ${piiOutputAction === opt ? "bg-primary text-primary-foreground border-primary" : "border-input text-muted-foreground hover:bg-muted"}`}
                >
                  {opt === "off" ? "Off" : opt === "redact" ? "Redact" : "Block"}
                </button>
              ))}
            </div>
          </div>

          {/* Categories */}
          {(piiInputAction !== "off" || piiOutputAction !== "off") && (
            <div className="space-y-2">
              <p className="text-sm font-medium">PII categories to detect</p>
              <p className="text-xs text-muted-foreground">
                Name and address use an LLM classifier; the rest use fast regex.
              </p>
              <div className="rounded-md border p-3 space-y-1">
                {(["email", "phone", "credit_card", "ssn", "name", "address"] as const).map((cat) => (
                  <label key={cat} className="flex items-center gap-2 cursor-pointer hover:bg-muted/50 rounded p-1.5 -mx-1.5">
                    <input
                      type="checkbox"
                      checked={piiCategories.includes(cat)}
                      onChange={() => {
                        const next = piiCategories.includes(cat)
                          ? piiCategories.filter((c) => c !== cat)
                          : [...piiCategories, cat]
                        setValue("pii_categories", next)
                      }}
                      className="h-4 w-4 rounded border-input"
                    />
                    <span className="text-sm capitalize">{cat.replace("_", " ")}</span>
                    {(cat === "name" || cat === "address") && (
                      <span className="text-xs text-amber-600">(LLM)</span>
                    )}
                  </label>
                ))}
              </div>
            </div>
          )}

          {/* Custom patterns */}
          {(piiInputAction !== "off" || piiOutputAction !== "off") && (
            <div className="space-y-1.5">
              <p className="text-sm font-medium">Custom patterns</p>
              <p className="text-xs text-muted-foreground">One regex per line. Invalid patterns are skipped.</p>
              <textarea
                rows={3}
                placeholder={"e.g.\nEMP-\\d{5}\nORD-[A-Z]{2}\\d{6}"}
                className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm font-mono placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring resize-none"
                {...register("pii_custom_patterns_text")}
              />
            </div>
          )}
        </CardContent>
      </Card>

      <FeatureGate feature="schedules">
        <SchedulesCard agentId={agentId} />
      </FeatureGate>

      <EmbedTokensCard agentId={agentId} />

      <Card className="max-w-2xl">
        <CardHeader>
          <CardTitle>Team chat</CardTitle>
          <CardDescription>
            Employees who only see the chat screen use your organization&apos;s default assistant.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {agent.is_default ? (
            <p className="flex items-center gap-2 text-sm text-muted-foreground">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-green-600" aria-hidden />
              This agent is the default for team chat.
            </p>
          ) : (
            <>
              <p className="text-sm text-muted-foreground">
                Set this agent as the one team members talk to when they open Chat.
              </p>
              <Button
                type="button"
                variant="secondary"
                disabled={setDefaultMutation.isPending}
                onClick={() => setDefaultMutation.mutate()}
              >
                {setDefaultMutation.isPending ? (
                  <>
                    <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                    Updating…
                  </>
                ) : (
                  "Set as default for team chat"
                )}
              </Button>
            </>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
