"use client"

import { useState } from "react"
import { useQueryClient } from "@tanstack/react-query"
import { AlertTriangle, CheckCircle2, Eye, EyeOff, Loader2 } from "lucide-react"

import { apiErrorMessage, connectionsApi } from "@/lib/api/connections"
import type { Connection, ConnectionCreate, ConnectionTestRequest, ConnectionTestResult } from "@/lib/types/model"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { cn } from "@/lib/utils/cn"
import {
  PROVIDER_PRESETS,
  apiShape,
  kindFromConnection,
  presetFor,
  type ConnectionKind,
} from "./providers"

export type ConnectionFormMode = "create" | "edit" | "replace_key"

interface ConnectionFormProps {
  mode?: ConnectionFormMode
  connection?: Connection
  onSaved?: (connection: Connection) => void
  onCancel?: () => void
  /** Ask for a model name and create its ModelRef together with the connection. */
  withModel?: boolean
}

export function ConnectionForm({ mode = "create", connection, onSaved, onCancel, withModel = false }: ConnectionFormProps) {
  const queryClient = useQueryClient()
  const initialKind: ConnectionKind = connection ? kindFromConnection(connection) : "openai"
  const initialPreset = presetFor(initialKind)

  const [kind, setKind] = useState<ConnectionKind>(initialKind)
  const [name, setName] = useState(connection?.name ?? "")
  const [baseUrl, setBaseUrl] = useState(connection?.base_url ?? initialPreset.baseUrl)
  // The pasted key lives only in this component's state; it is cleared after a successful save.
  const [model, setModel] = useState("")
  const [apiKey, setApiKey] = useState("")
  const [showKey, setShowKey] = useState(false)
  const [useEnv, setUseEnv] = useState(connection?.auth_type?.toLowerCase() === "env")
  const [envVar, setEnvVar] = useState(connection?.api_key_env_var ?? "")
  const [apiVersion, setApiVersion] = useState(
    (connection?.config as { api_version?: string } | null)?.api_version ?? ""
  )
  const [advancedOpen, setAdvancedOpen] = useState(useEnv)
  const [testing, setTesting] = useState(false)
  const [saving, setSaving] = useState(false)
  const [test, setTest] = useState<{ sig: string; result: ConnectionTestResult } | null>(null)
  const [error, setError] = useState<string | null>(null)

  const preset = presetFor(kind)
  const isReplace = mode === "replace_key"
  const isEdit = mode === "edit"
  const showKeyField = !isEdit && (preset.needsKey || kind === "custom_compatible") && !(useEnv && !isReplace)
  const effectiveUrl = preset.urlEditable ? baseUrl.trim() : preset.baseUrl

  const signature = JSON.stringify([kind, effectiveUrl, apiKey, useEnv, envVar, apiVersion])
  const testResult = test && test.sig === signature ? test.result : null

  const selectKind = (k: ConnectionKind) => {
    setKind(k)
    setBaseUrl(presetFor(k).baseUrl)
    setError(null)
  }

  const draftRequest = (): ConnectionTestRequest => {
    const shape = apiShape(kind)
    const req: ConnectionTestRequest = {
      provider: shape.provider,
      connection_type: shape.connection_type,
    }
    if (effectiveUrl && (preset.sendUrl || preset.urlEditable)) req.base_url = effectiveUrl
    if (apiKey) req.api_key = apiKey
    else if (useEnv && envVar.trim()) req.api_key_env_var = envVar.trim()
    if (kind === "azure_openai" && apiVersion.trim()) req.api_version = apiVersion.trim()
    return req
  }

  const runTest = async () => {
    setTesting(true)
    setError(null)
    const sig = signature
    try {
      const res =
        isEdit && connection ? await connectionsApi.testSaved(connection.id) : await connectionsApi.testDraft(draftRequest())
      setTest({ sig, result: res.data })
    } catch (e) {
      setTest({ sig, result: { ok: false, error: apiErrorMessage(e, "Test failed") } })
    } finally {
      setTesting(false)
    }
  }

  const validate = (): string | null => {
    if (!isReplace && !name.trim()) return "Name is required"
    if (!isReplace && preset.urlEditable && kind !== "ollama" && !baseUrl.trim()) {
      return kind === "azure_openai" ? "Azure resource endpoint is required" : "Base URL is required"
    }
    if (withModel && mode === "create" && !model.trim()) return "Model name is required"
    if (isReplace && !apiKey) return "Paste the new API key"
    if (mode === "create" && preset.needsKey && !apiKey && !useEnv) {
      return "Paste an API key, or use a server environment variable under Advanced"
    }
    return null
  }

  const save = async () => {
    const problem = validate()
    if (problem) {
      setError(problem)
      return
    }
    setSaving(true)
    setError(null)
    try {
      let saved: Connection
      if (isReplace && connection) {
        const res = await connectionsApi.update(connection.id, { auth_type: "stored", api_key: apiKey })
        saved = res.data
      } else {
        const shape = apiShape(kind)
        const config: Record<string, unknown> = { ...(connection?.config ?? {}) }
        if (shape.source) config.source = shape.source
        if (kind === "azure_openai") {
          if (apiVersion.trim()) config.api_version = apiVersion.trim()
          else delete config.api_version
        }
        const payload: Partial<ConnectionCreate> = {
          name: name.trim(),
          connection_type: shape.connection_type,
          provider: shape.provider,
          base_url: effectiveUrl && (preset.sendUrl || preset.urlEditable) ? effectiveUrl : undefined,
          config,
        }
        if (withModel && mode === "create" && model.trim()) payload.default_model = model.trim()
        if (kind === "ollama") {
          payload.auth_type = "none"
        } else if (apiKey) {
          payload.auth_type = "stored"
          payload.api_key = apiKey
        } else if (useEnv) {
          payload.auth_type = "env"
          payload.api_key_env_var = envVar.trim() || undefined
        } else if (mode === "create") {
          payload.auth_type = kind === "custom_compatible" ? "none" : "env"
        }
        const res =
          isEdit && connection
            ? await connectionsApi.update(connection.id, payload)
            : await connectionsApi.create(payload as ConnectionCreate)
        saved = res.data
      }
      setApiKey("")
      setShowKey(false)
      setTest(null)
      await queryClient.invalidateQueries({ queryKey: ["connections"] })
      await queryClient.invalidateQueries({ queryKey: ["model-refs"] })
      queryClient.removeQueries({ queryKey: ["connection-models", saved.id] })
      onSaved?.(saved)
    } catch (e) {
      const msg = apiErrorMessage(e, "Could not save the connection")
      if (msg.includes("APEX_ENCRYPTION_KEY")) setAdvancedOpen(true)
      setError(msg)
    } finally {
      setSaving(false)
    }
  }

  const encryptionMissing = error?.includes("APEX_ENCRYPTION_KEY")
  const unverified = !!apiKey && !testResult?.ok
  const canTest = isEdit || !!apiKey || (useEnv && !!envVar.trim()) || kind === "ollama" || kind === "custom_compatible"

  return (
    <div className="space-y-4">
      {mode === "create" && (
        <div className="space-y-2">
          <Label>Provider</Label>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4" role="radiogroup" aria-label="Provider">
            {PROVIDER_PRESETS.map((p) => (
              <button
                key={p.kind}
                type="button"
                role="radio"
                aria-checked={kind === p.kind}
                onClick={() => selectKind(p.kind)}
                className={cn(
                  "rounded-md border p-3 text-left transition-colors hover:bg-muted",
                  kind === p.kind && "border-primary bg-primary/10 ring-1 ring-primary/30"
                )}
              >
                <div className="text-sm font-medium">{p.label}</div>
                <div className="text-xs text-muted-foreground">{p.description}</div>
              </button>
            ))}
          </div>
        </div>
      )}

      {!isReplace && (
        <div className="space-y-2">
          <Label htmlFor="conn_name">Name</Label>
          <Input id="conn_name" placeholder="e.g., OpenAI production" value={name} onChange={(e) => setName(e.target.value)} />
        </div>
      )}

      {!isReplace && (
        <div className="space-y-2">
          <Label htmlFor="conn_base_url">
            {kind === "azure_openai" ? "Azure resource endpoint" : "Base URL"}
          </Label>
          <Input
            id="conn_base_url"
            value={preset.urlEditable ? baseUrl : preset.baseUrl}
            readOnly={!preset.urlEditable}
            disabled={!preset.urlEditable}
            placeholder={kind === "azure_openai" ? "https://your-resource.openai.azure.com" : "http://localhost:8000/v1"}
            onChange={(e) => setBaseUrl(e.target.value)}
          />
        </div>
      )}

      {withModel && mode === "create" && (
        <div className="space-y-2">
          <Label htmlFor="conn_model">Model</Label>
          <Input
            id="conn_model"
            placeholder="e.g., gpt-4o-mini, claude-sonnet-4-5, llama3.1"
            value={model}
            onChange={(e) => setModel(e.target.value)}
          />
        </div>
      )}

      {showKeyField && (
        <div className="space-y-2">
          <Label htmlFor="conn_api_key">{isReplace ? "New API key" : "API key"}</Label>
          <div className="flex gap-2">
            <Input
              id="conn_api_key"
              type={showKey ? "text" : "password"}
              autoComplete="off"
              spellCheck={false}
              placeholder="Paste your provider API key"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
            />
            <Button
              type="button"
              variant="outline"
              size="icon"
              onClick={() => setShowKey((s) => !s)}
              aria-label={showKey ? "Hide key" : "Show key"}
            >
              {showKey ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">
            Stored encrypted on the server. It is never shown again, only the last 4 characters.
          </p>
        </div>
      )}

      {isEdit && (
        <p className="text-xs text-muted-foreground">
          To change the key, use &quot;Replace key&quot; on the connection.
        </p>
      )}

      {!isReplace && (
        <details
          className="rounded-md border p-3"
          open={advancedOpen}
          onToggle={(e) => setAdvancedOpen((e.currentTarget as HTMLDetailsElement).open)}
        >
          <summary className="cursor-pointer text-sm font-medium">Advanced</summary>
          <div className="mt-3 space-y-3">
            {kind !== "ollama" && (
              <>
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={useEnv}
                    onChange={(e) => setUseEnv(e.target.checked)}
                    aria-label="Read key from server environment variable"
                  />
                  Read key from server environment variable
                </label>
                {useEnv && (
                  <div className="space-y-1">
                    <Label htmlFor="conn_env_var">Variable name</Label>
                    <Input
                      id="conn_env_var"
                      placeholder={preset.keyEnvPlaceholder || "e.g., OPENAI_API_KEY"}
                      value={envVar}
                      onChange={(e) => setEnvVar(e.target.value)}
                    />
                    <p className="text-xs text-muted-foreground">
                      Name of the variable on the Apex server, not the secret. Empty uses the provider default.
                    </p>
                  </div>
                )}
              </>
            )}
            {kind === "azure_openai" && (
              <div className="space-y-1">
                <Label htmlFor="conn_api_version">Azure API version</Label>
                <Input
                  id="conn_api_version"
                  placeholder="2024-02-01"
                  value={apiVersion}
                  onChange={(e) => setApiVersion(e.target.value)}
                />
              </div>
            )}
          </div>
        </details>
      )}

      {testResult && (
        <div
          role="status"
          className={cn(
            "flex items-start gap-2 rounded-md border p-3 text-sm",
            testResult.ok ? "border-green-500/40 text-green-700 dark:text-green-400" : "border-destructive/40 text-destructive"
          )}
        >
          {testResult.ok ? <CheckCircle2 className="mt-0.5 h-4 w-4" /> : <AlertTriangle className="mt-0.5 h-4 w-4" />}
          <span>
            {testResult.ok
              ? `Connected — ${testResult.model_count ?? 0} models available`
              : testResult.error || "Connection failed"}
          </span>
        </div>
      )}

      {unverified && (
        <p className="flex items-center gap-2 text-xs text-amber-700 dark:text-amber-300">
          <AlertTriangle className="h-3.5 w-3.5" />
          This key has not been verified. You can save anyway, but requests may fail until it is fixed.
        </p>
      )}

      {error && (
        <div role="alert" className="rounded-md border border-destructive/40 p-3 text-sm text-destructive">
          {error}
          {encryptionMissing && (
            <p className="mt-1 text-foreground">
              Alternatively, open <span className="font-medium">Advanced</span> and read the key from a server
              environment variable.
            </p>
          )}
        </div>
      )}

      <div className="flex flex-wrap items-center justify-end gap-2">
        {onCancel && (
          <Button type="button" variant="outline" onClick={onCancel} disabled={saving}>
            Cancel
          </Button>
        )}
        <Button type="button" variant="secondary" onClick={runTest} disabled={testing || saving || !canTest}>
          {testing ? (
            <>
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />
              Testing...
            </>
          ) : (
            "Test connection"
          )}
        </Button>
        <Button type="button" onClick={save} disabled={saving || testing}>
          {saving ? (
            <>
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />
              Saving...
            </>
          ) : isReplace ? (
            "Save new key"
          ) : isEdit ? (
            "Save changes"
          ) : (
            "Save connection"
          )}
        </Button>
      </div>
    </div>
  )
}
