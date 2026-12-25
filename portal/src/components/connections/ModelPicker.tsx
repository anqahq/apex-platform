"use client"

import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Loader2 } from "lucide-react"

import { connectionsApi } from "@/lib/api/connections"
import { Combobox } from "@/components/ui/combobox"
import { Input } from "@/components/ui/input"

interface ModelPickerProps {
  id?: string
  connectionId?: string
  value: string
  onChange: (value: string) => void
  placeholder?: string
}

/** Searchable list of the connection's models, with free text always available. */
export function ModelPicker({ id, connectionId, value, onChange, placeholder }: ModelPickerProps) {
  const [custom, setCustom] = useState(false)

  const { data, isLoading, isError } = useQuery({
    queryKey: ["connection-models", connectionId],
    queryFn: async () => (await connectionsApi.models(connectionId as string)).data,
    enabled: !!connectionId,
    staleTime: 5 * 60 * 1000,
    retry: false,
  })

  const options = (data ?? []).map((m) => ({
    value: m.id,
    label: m.id,
    description: m.name && m.name !== m.id ? m.name : undefined,
  }))

  const freeText = !connectionId || custom || isError || (data !== undefined && data.length === 0)

  if (connectionId && isLoading) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" />
        Loading models from the provider...
      </div>
    )
  }

  if (freeText) {
    return (
      <div className="space-y-1">
        <Input id={id} value={value} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} />
        {connectionId && isError && (
          <p className="text-xs text-muted-foreground">
            Could not load the model list from the provider; type the model id instead.
          </p>
        )}
        {connectionId && !isError && data !== undefined && data.length === 0 && (
          <p className="text-xs text-muted-foreground">The provider returned no models; type the model id instead.</p>
        )}
        {connectionId && custom && !isError && (
          <button
            type="button"
            className="text-xs text-primary underline"
            onClick={() => setCustom(false)}
          >
            Pick from the provider&apos;s models
          </button>
        )}
      </div>
    )
  }

  return (
    <div className="space-y-1">
      <Combobox
        options={options}
        value={value}
        onValueChange={onChange}
        placeholder="Select a model..."
        searchPlaceholder="Search models..."
        emptyText="No matching model."
      />
      <button type="button" className="text-xs text-primary underline" onClick={() => setCustom(true)}>
        Use custom id
      </button>
    </div>
  )
}
