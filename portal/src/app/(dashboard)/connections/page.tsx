"use client"

import { useState } from "react"
import { useForm } from "react-hook-form"
import { z } from "zod"
import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Plug, Loader2, Trash2, Pencil, X } from "lucide-react"

import { connectionsApi } from "@/lib/api/connections"
import type { Connection, ConnectionCreate } from "@/lib/types/model"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Combobox } from "@/components/ui/combobox"

/** UI-only; mapped to API `connection_type` + `provider` on submit (see MVP plan Phase 2.3). */
const connectionKindSchema = z.enum([
  "openai",
  "anthropic",
  "groq",
  "openrouter",
  "azure_openai",
  "ollama",
  "custom_compatible",
])

const schema = z
  .object({
    name: z.string().min(1),
    kind: connectionKindSchema,
    base_url: z.string().optional(),
    auth_type: z.enum(["env", "none"]),
    api_key_env_var: z.string().optional(),
    api_version: z.string().optional(),
  })
  .superRefine((data, ctx) => {
    if (data.kind === "custom_compatible" && !(data.base_url || "").trim()) {
      ctx.addIssue({
        code: "custom",
        message: "Base URL is required",
        path: ["base_url"],
      })
    }
    if (data.kind === "azure_openai" && !(data.base_url || "").trim()) {
      ctx.addIssue({
        code: "custom",
        message: "Azure resource endpoint is required",
        path: ["base_url"],
      })
    }
  })

type FormData = z.infer<typeof schema>

function normalizeAuthType(authType: string | null | undefined): "env" | "none" {
  const v = (authType || "").toLowerCase()
  return v === "none" ? "none" : "env"
}

function kindFromConnection(c: Connection): z.infer<typeof connectionKindSchema> {
  const p = (c.provider || "").toLowerCase()
  if (p === "azure_openai") return "azure_openai"
  if (p === "openai") return "openai"
  if (p === "anthropic") return "anthropic"
  if (p === "groq") return "groq"
  if (p === "openrouter") return "openrouter"
  if (p === "openai_compatible") {
    const src = (c.config as { source?: string } | null)?.source
    if (src === "ollama") return "ollama"
    return "custom_compatible"
  }
  if (p === "ollama") return "ollama"
  return "custom_compatible"
}

function connectionSummaryLabel(c: Connection): string {
  const kind = kindFromConnection(c)
  const labels: Record<string, string> = {
    openai: "OpenAI",
    anthropic: "Anthropic",
    groq: "Groq",
    openrouter: "OpenRouter",
    azure_openai: "Azure OpenAI",
    ollama: "Ollama",
    custom_compatible: "OpenAI-compatible",
  }
  return labels[kind] || c.provider
}

function buildConnectionPayload(data: FormData): ConnectionCreate {
  const name = data.name.trim()
  const url = data.base_url?.trim()
  const apiVer = data.api_version?.trim()

  switch (data.kind) {
    case "openai":
    case "anthropic":
    case "groq":
    case "openrouter":
      return {
        name,
        connection_type: "vendor_api",
        provider: data.kind,
        base_url: url || (data.kind === "openrouter" ? OPENROUTER_BASE_URL : undefined),
        auth_type: data.auth_type,
        api_key_env_var: data.api_key_env_var?.trim() || undefined,
        config: {},
      }
    case "azure_openai":
      return {
        name,
        connection_type: "vendor_api",
        provider: "azure_openai",
        base_url: url || undefined,
        auth_type: data.auth_type,
        api_key_env_var: data.api_key_env_var?.trim() || undefined,
        config: apiVer ? { api_version: apiVer } : {},
      }
    case "ollama":
      return {
        name,
        connection_type: "openai_compatible",
        provider: "openai_compatible",
        base_url: url || "http://localhost:11434/v1",
        auth_type: "none",
        api_key_env_var: undefined,
        config: { source: "ollama" },
      }
    case "custom_compatible":
      return {
        name,
        connection_type: "openai_compatible",
        provider: "openai_compatible",
        base_url: url,
        auth_type: data.auth_type,
        api_key_env_var: data.api_key_env_var?.trim() || undefined,
        config: { source: "custom" },
      }
  }
}

const OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

const kindOptions = [
  { value: "openai", label: "OpenAI", description: "api.openai.com" },
  { value: "anthropic", label: "Anthropic", description: "Claude API" },
  { value: "groq", label: "Groq", description: "Groq OpenAI-compatible API" },
  { value: "openrouter", label: "OpenRouter", description: "openrouter.ai OpenAI-compatible API" },
  { value: "azure_openai", label: "Azure OpenAI", description: "Resource endpoint + deployment as model ref" },
  {
    value: "ollama",
    label: "Ollama",
    description: "Local OpenAI-compatible API → stored as openai_compatible",
  },
  {
    value: "custom_compatible",
    label: "Custom OpenAI-compatible",
    description: "vLLM, LM Studio, TGI, etc.",
  },
]

const authTypeOptions = [
  { value: "env", label: "Environment variable", description: "API key from server env (name below)" },
  { value: "none", label: "No auth", description: "No API key header" },
]

export default function ConnectionsPage() {
  const queryClient = useQueryClient()
  const [editingId, setEditingId] = useState<string | null>(null)

  const { data: connections, isLoading } = useQuery({
    queryKey: ["connections"],
    queryFn: async () => {
      const res = await connectionsApi.list()
      return res.data as Connection[]
    },
  })

  const createMutation = useMutation({
    mutationFn: async (payload: ConnectionCreate) => {
      const res = await connectionsApi.create(payload)
      return res.data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["connections"] })
    },
  })

  const updateMutation = useMutation({
    mutationFn: async ({ id, payload }: { id: string; payload: Partial<ConnectionCreate> }) => {
      const res = await connectionsApi.update(id, payload)
      return res.data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["connections"] })
      queryClient.invalidateQueries({ queryKey: ["model-refs"] })
    },
  })

  const deleteMutation = useMutation({
    mutationFn: async (id: string) => {
      await connectionsApi.delete(id)
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["connections"] })
      queryClient.invalidateQueries({ queryKey: ["model-refs"] })
    },
  })

  const {
    register,
    handleSubmit,
    watch,
    setValue,
    reset,
    formState: { errors },
  } = useForm<FormData>({
    resolver: zodResolver(schema),
    defaultValues: {
      kind: "openai",
      auth_type: "env",
    },
  })

  const onSubmit = async (data: FormData) => {
    await createMutation.mutateAsync(buildConnectionPayload(data))
    reset({ kind: "openai", auth_type: "env" })
  }

  const kind = watch("kind")
  const authType = watch("auth_type")

  const {
    register: registerEdit,
    handleSubmit: handleSubmitEdit,
    watch: watchEdit,
    setValue: setValueEdit,
    reset: resetEdit,
    formState: { errors: editErrors },
  } = useForm<FormData>({
    resolver: zodResolver(schema),
    defaultValues: {
      kind: "openai",
      auth_type: "env",
    },
  })

  const editKind = watchEdit("kind")
  const editAuthType = watchEdit("auth_type")

  const beginEdit = (c: Connection) => {
    setEditingId(c.id)
    resetEdit({
      name: c.name,
      kind: kindFromConnection(c),
      base_url: c.base_url || undefined,
      auth_type: normalizeAuthType(c.auth_type),
      api_key_env_var: c.api_key_env_var || undefined,
      api_version: (c.config as { api_version?: string } | null)?.api_version || undefined,
    })
  }

  const cancelEdit = () => {
    setEditingId(null)
    resetEdit({ kind: "openai", auth_type: "env" })
  }

  const onSubmitEdit = async (data: FormData) => {
    if (!editingId) return
    await updateMutation.mutateAsync({
      id: editingId,
      payload: buildConnectionPayload(data),
    })
    cancelEdit()
  }

  const onKindChange = (setValueFn: typeof setValue, v: string) => {
    setValueFn("kind", v as FormData["kind"], { shouldValidate: true })
    if (v === "ollama") {
      setValueFn("auth_type", "none", { shouldValidate: true })
    } else if (["openai", "anthropic", "groq", "openrouter", "azure_openai"].includes(v)) {
      setValueFn("auth_type", "env", { shouldValidate: true })
    }
  }

  const baseUrlLabel =
    kind === "azure_openai"
      ? "Azure resource endpoint"
      : kind === "custom_compatible"
        ? "Base URL (required)"
        : "Base URL (optional)"

  const baseUrlPlaceholder =
    kind === "ollama"
      ? "http://localhost:11434/v1"
      : kind === "openrouter"
        ? OPENROUTER_BASE_URL
      : kind === "custom_compatible"
        ? "http://localhost:8000/v1"
        : kind === "azure_openai"
          ? "https://your-resource.openai.azure.com"
          : "Leave empty for provider default"

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Plug className="h-6 w-6 text-primary" />
        <div>
          <h1 className="text-3xl font-bold">Connections</h1>
          <p className="text-muted-foreground">Configure vendor APIs or self-hosted OpenAI-compatible endpoints</p>
        </div>
      </div>

      <Card className="max-w-2xl">
        <CardHeader>
          <CardTitle>Create Connection</CardTitle>
          <CardDescription>Ollama and custom servers are stored as provider openai_compatible with a base URL</CardDescription>
        </CardHeader>
        <form onSubmit={handleSubmit(onSubmit)}>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="name">Name</Label>
              <Input id="name" placeholder="e.g., Groq Prod" {...register("name")} />
              {errors.name && <p className="text-sm text-destructive">Name is required</p>}
            </div>

            <div className="space-y-2">
              <Label>Provider</Label>
              <Combobox
                options={kindOptions}
                value={kind}
                onValueChange={(v) => onKindChange(setValue, v)}
                placeholder="Select provider..."
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="base_url">{baseUrlLabel}</Label>
              <Input id="base_url" placeholder={baseUrlPlaceholder} {...register("base_url")} />
              {errors.base_url && (
                <p className="text-sm text-destructive">{errors.base_url.message as string}</p>
              )}
              {kind === "ollama" && (
                <p className="text-xs text-muted-foreground">
                  Default URL is used if empty. Model ref <span className="font-medium">runtime_id</span> is the Ollama model name.
                </p>
              )}
            </div>

            {kind === "azure_openai" && (
              <div className="space-y-2">
                <Label htmlFor="api_version">API Version</Label>
                <Input id="api_version" placeholder="2024-02-01" {...register("api_version")} />
                <p className="text-xs text-muted-foreground">Use the API version from Azure AI Foundry / OpenAI resource</p>
              </div>
            )}

            <div className="space-y-2">
              <Label>Auth</Label>
              <Combobox
                options={authTypeOptions}
                value={authType}
                onValueChange={(v) => setValue("auth_type", v as "env" | "none", { shouldValidate: true })}
                placeholder="Select auth type..."
                disabled={kind === "ollama"}
              />
              {kind === "ollama" && (
                <p className="text-xs text-muted-foreground">Ollama connections use no API key by default</p>
              )}
            </div>

            {authType === "env" && kind !== "ollama" && (
              <div className="space-y-2">
                <Label htmlFor="api_key_env_var">API key env var (optional)</Label>
                <Input
                  id="api_key_env_var"
                  placeholder={
                    kind === "azure_openai"
                      ? "AZURE_OPENAI_API_KEY"
                      : kind === "custom_compatible"
                        ? "OPENAI_API_KEY or custom"
                        : "e.g., OPENAI_API_KEY"
                  }
                  {...register("api_key_env_var")}
                />
                <p className="text-xs text-muted-foreground">
                  Name of the variable on the Apex container, not the secret value. Empty uses defaults (OpenAI /
                  Anthropic / Groq / Azure / OPENAI_API_KEY for custom compatible).
                </p>
              </div>
            )}

            <Button type="submit" disabled={createMutation.isPending}>
              {createMutation.isPending ? (
                <>
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                  Creating...
                </>
              ) : (
                "Create Connection"
              )}
            </Button>
          </CardContent>
        </form>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Existing Connections</CardTitle>
          <CardDescription>Used by model refs and agents</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {editingId && (
            <Card className="border-primary/40">
              <CardHeader className="pb-3">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <CardTitle className="text-base">Edit Connection</CardTitle>
                    <CardDescription>Updates stored provider and URL; keys stay in environment variables</CardDescription>
                  </div>
                  <Button variant="ghost" size="icon" onClick={cancelEdit}>
                    <X className="h-4 w-4" />
                  </Button>
                </div>
              </CardHeader>
              <form onSubmit={handleSubmitEdit(onSubmitEdit)}>
                <CardContent className="space-y-4">
                  <div className="space-y-2">
                    <Label htmlFor="edit_name">Name</Label>
                    <Input id="edit_name" {...registerEdit("name")} />
                    {editErrors.name && <p className="text-sm text-destructive">Name is required</p>}
                  </div>

                  <div className="space-y-2">
                    <Label>Provider</Label>
                    <Combobox
                      options={kindOptions}
                      value={editKind}
                      onValueChange={(v) => onKindChange(setValueEdit, v)}
                      placeholder="Select provider..."
                    />
                  </div>

                  <div className="space-y-2">
                    <Label htmlFor="edit_base_url">
                      {editKind === "azure_openai"
                        ? "Azure resource endpoint"
                        : editKind === "custom_compatible"
                          ? "Base URL (required)"
                          : "Base URL (optional)"}
                    </Label>
                    <Input
                      id="edit_base_url"
                      placeholder={
                        editKind === "ollama"
                          ? "http://localhost:11434/v1"
                          : editKind === "custom_compatible"
                            ? "http://localhost:8000/v1"
                            : editKind === "azure_openai"
                              ? "https://your-resource.openai.azure.com"
                              : "Leave empty for provider default"
                      }
                      {...registerEdit("base_url")}
                    />
                    {editErrors.base_url && (
                      <p className="text-sm text-destructive">{editErrors.base_url.message as string}</p>
                    )}
                  </div>

                  {editKind === "azure_openai" && (
                    <div className="space-y-2">
                      <Label htmlFor="edit_api_version">API Version</Label>
                      <Input id="edit_api_version" placeholder="2024-02-01" {...registerEdit("api_version")} />
                    </div>
                  )}

                  <div className="space-y-2">
                    <Label>Auth</Label>
                    <Combobox
                      options={authTypeOptions}
                      value={editAuthType}
                      onValueChange={(v) =>
                        setValueEdit("auth_type", v as "env" | "none", { shouldValidate: true })
                      }
                      placeholder="Select auth type..."
                      disabled={editKind === "ollama"}
                    />
                  </div>

                  {editAuthType === "env" && editKind !== "ollama" && (
                    <div className="space-y-2">
                      <Label htmlFor="edit_api_key_env_var">API key env var (optional)</Label>
                      <Input id="edit_api_key_env_var" {...registerEdit("api_key_env_var")} />
                    </div>
                  )}

                  <div className="flex items-center justify-end gap-2">
                    <Button type="button" variant="outline" onClick={cancelEdit} disabled={updateMutation.isPending}>
                      Cancel
                    </Button>
                    <Button type="submit" disabled={updateMutation.isPending}>
                      {updateMutation.isPending ? (
                        <>
                          <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                          Saving...
                        </>
                      ) : (
                        "Save changes"
                      )}
                    </Button>
                  </div>
                </CardContent>
              </form>
            </Card>
          )}

          {isLoading && (
            <div className="flex items-center gap-2 text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" />
              Loading...
            </div>
          )}
          {!isLoading && (!connections || connections.length === 0) && (
            <p className="text-sm text-muted-foreground">No connections yet.</p>
          )}
          {connections?.map((c) => (
            <div key={c.id} className="flex items-center justify-between rounded-md border p-3">
              <div className="space-y-1">
                <div className="font-medium">{c.name}</div>
                <div className="text-sm text-muted-foreground">
                  {connectionSummaryLabel(c)} • {c.connection_type} / {c.provider}
                  {c.base_url ? ` • ${c.base_url}` : ""}
                </div>
                {c.auth_type?.toLowerCase() !== "none" && (
                  <div className="text-xs text-muted-foreground">
                    Auth: env var {c.api_key_env_var || "(default for provider)"}
                  </div>
                )}
              </div>
              <div className="flex items-center gap-1">
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={() => beginEdit(c)}
                  disabled={deleteMutation.isPending || updateMutation.isPending}
                  aria-label="Edit connection"
                >
                  <Pencil className="h-4 w-4" />
                </Button>
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={() => deleteMutation.mutate(c.id)}
                  disabled={deleteMutation.isPending || updateMutation.isPending}
                  aria-label="Delete connection"
                >
                  <Trash2 className="h-4 w-4" />
                </Button>
              </div>
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  )
}
