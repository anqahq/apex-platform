"use client"

import { useRouter } from "next/navigation"
import { useForm } from "react-hook-form"
import { zodResolver } from "@hookform/resolvers/zod"
import { z } from "zod"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { agentsApi } from "@/lib/api/agents"
import { connectionsApi } from "@/lib/api/connections"
import { modelRefsApi } from "@/lib/api/model-refs"
import { knowledgeApi } from "@/lib/api/knowledge"
import { useToolsList } from "@/lib/hooks/useTools"
import { useAgentStore } from "@/lib/store/agentStore"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card"
import { ArrowLeft, Loader2 } from "lucide-react"
import Link from "next/link"
import { PermissionGate } from "@/components/auth/PermissionGate"
import { NeedsPermission } from "@/components/auth/NeedsPermission"
import { usePermissions } from "@/lib/hooks/usePermissions"
import { StartFromPack } from "@/components/packs/StartFromPack"
import { Combobox } from "@/components/ui/combobox"
import type { AgentCreate } from "@/lib/types/agent"
import type { Connection, ModelRef } from "@/lib/types/model"
import type { KnowledgeBase } from "@/lib/types/knowledge"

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
  accepts_attachments: z.boolean().optional(),
  accepted_mime_types: z.array(z.string()).optional(),
})

type AgentFormData = z.infer<typeof agentSchema>

function transformFormDataToApi(data: AgentFormData): AgentCreate {
  if (!data.model_ref_id) {
    throw new Error("ModelRef ID is required")
  }

  const result: AgentCreate = {
    name: String(data.name).trim(),
    model_ref_id: data.model_ref_id,
    max_iterations: data.max_iterations || 10,
    config: {},
  }

  // Add optional fields only if they have values
  if (data.description?.trim()) result.description = data.description.trim()
  if (data.system_message?.trim()) result.system_message = data.system_message.trim()
  if (data.temperature !== undefined && data.temperature !== null) result.temperature = data.temperature
  if (data.max_tokens !== undefined && data.max_tokens !== null) result.max_tokens = data.max_tokens
  result.tool_ids = data.tool_ids ?? []
  result.knowledge_base_ids = data.knowledge_base_ids ?? []
  result.accepted_mime_types = data.accepts_attachments ? (data.accepted_mime_types ?? []) : null

  return result
}

export default function CreateAgentPage() {
  return (
    <PermissionGate
      permission="agents:edit"
      fallback={<NeedsPermission permission="agents:edit" what="create agents" />}
    >
      <CreateAgentForm />
    </PermissionGate>
  )
}

function CreateAgentForm() {
  const router = useRouter()
  const queryClient = useQueryClient()
  const { setSelectedAgent } = useAgentStore()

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

  const {
    register,
    handleSubmit,
    watch,
    setValue,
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
      accepts_attachments: false,
      accepted_mime_types: ["image/jpeg", "image/png", "image/webp", "image/gif"],
    },
  })

  const selectedConnectionId = watch("connection_id")
  const selectedModelRefId = watch("model_ref_id")
  const selectedToolIds = watch("tool_ids") ?? []
  const selectedKbIds = watch("knowledge_base_ids") ?? []
  const acceptsAttachments = watch("accepts_attachments") ?? false
  const selectedMimeTypes = watch("accepted_mime_types") ?? []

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

  const createAgentMutation = useMutation({
    mutationFn: async (apiData: AgentCreate) => {
      // Data is already transformed in onSubmit
      const response = await agentsApi.create(apiData)
      return response.data
    },
    onSuccess: (agent) => {
      // Invalidate agents list to refetch
      queryClient.invalidateQueries({ queryKey: ["agents"] })
      
      // Auto-select the newly created agent
      setSelectedAgent(agent)
      
      // Redirect to agents page
      router.push("/agents")
    },
    onError: (error: any) => {
      console.error("Failed to create agent:", error)
      // You can add toast notification here
    },
  })

  const onSubmit = async (data: AgentFormData) => {
    // Ensure transformation happens before sending
    const transformedData = transformFormDataToApi(data)
    await createAgentMutation.mutateAsync(transformedData as any)
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-4">
        <Link href="/agents">
          <Button variant="ghost" size="icon">
            <ArrowLeft className="h-4 w-4" />
          </Button>
        </Link>
        <div>
          <h1 className="text-3xl font-bold">Create Agent</h1>
          <p className="text-muted-foreground">
            Create a new AI agent with custom configuration
          </p>
        </div>
      </div>

      <Card className="max-w-2xl">
        <CardHeader>
          <CardTitle>Start from a pack</CardTitle>
          <CardDescription>Install a ready-made agent with knowledge and a test suite, or import your own pack.</CardDescription>
        </CardHeader>
        <CardContent>
          <StartFromPack />
        </CardContent>
      </Card>

      <Card className="max-w-2xl">
        <CardHeader>
          <CardTitle>Agent Details</CardTitle>
          <CardDescription>
            Fill in the information to create your new agent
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
                  // Reset model selection when connection changes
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
            <Button type="submit" disabled={isSubmitting || createAgentMutation.isPending}>
              {isSubmitting || createAgentMutation.isPending ? (
                <>
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                  Creating...
                </>
              ) : (
                "Create Agent"
              )}
            </Button>
          </CardFooter>
        </form>
      </Card>
    </div>
  )
}
