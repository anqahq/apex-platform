"use client"

import Link from "next/link"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Plus, Bot, Loader2, Pencil, Star, AlertCircle } from "lucide-react"
import { agentsApi } from "@/lib/api/agents"
import type { Agent } from "@/lib/types/agent"
import { useAgentStore } from "@/lib/store/agentStore"
import { usePermissions } from "@/lib/hooks/usePermissions"

export default function AgentsPage() {
  const queryClient = useQueryClient()
  const { setSelectedAgent } = useAgentStore()
  const canEdit = usePermissions().hasPermission("agents:edit")

  const setDefaultMutation = useMutation({
    mutationFn: (id: string) => agentsApi.setDefault(id).then((r) => r.data),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ["agents"] })
      queryClient.invalidateQueries({ queryKey: ["agent", updated.id] })
      queryClient.invalidateQueries({ queryKey: ["default-agent"] })
      setSelectedAgent(updated)
    },
  })

  const { data: agents, isLoading, error, refetch } = useQuery({
    queryKey: ["agents"],
    queryFn: async () => {
      try {
        const response = await agentsApi.list()
        return response.data
      } catch (error: any) {
        if (error?.response?.status === 404) {
          return []
        }
        throw error
      }
    },
  })

  const handleSelectAgent = (agent: Agent) => {
    setSelectedAgent(agent)
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-3xl font-bold">Agents</h1>
          <p className="text-muted-foreground">
            Manage your AI agents
          </p>
        </div>
        {canEdit && (
          <Button asChild>
            <Link href="/agents/new">
              <Plus className="mr-2 h-4 w-4" />
              Create Agent
            </Link>
          </Button>
        )}
      </div>

      {isLoading && (
        <div className="flex items-center justify-center py-12">
          <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
        </div>
      )}

      {error && (
        <Card>
          <CardContent className="pt-6">
            <div className="flex flex-col items-center gap-3 py-8 text-center">
              <AlertCircle className="h-10 w-10 text-destructive" />
              <div>
                <p className="font-medium text-destructive">Failed to load agents</p>
                <p className="text-sm text-muted-foreground mt-1">Something went wrong. Please try again.</p>
              </div>
              <Button variant="outline" size="sm" onClick={() => refetch()}>
                Retry
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {!isLoading && !error && (!agents || agents.length === 0) && (
        <Card>
          <CardContent className="pt-6">
            <div className="text-center py-12">
              <Bot className="h-12 w-12 mx-auto text-muted-foreground mb-4" />
              <h3 className="text-lg font-semibold mb-2">No agents yet</h3>
              <p className="text-muted-foreground mb-4">
                {canEdit
                  ? "Create your first agent to get started"
                  : "Ask an admin to create an agent"}
              </p>
              {canEdit && (
                <Button asChild>
                  <Link href="/agents/new">
                    <Plus className="mr-2 h-4 w-4" />
                    Create Agent
                  </Link>
                </Button>
              )}
            </div>
          </CardContent>
        </Card>
      )}

      {!isLoading && !error && agents && agents.length > 0 && (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {agents.map((agent) => (
            <Card
              key={agent.id}
              className="cursor-pointer hover:shadow-md transition-shadow"
              onClick={() => handleSelectAgent(agent)}
            >
              <CardHeader>
                <div className="flex items-start justify-between gap-2">
                  <div className="flex min-w-0 flex-1 flex-col gap-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <Bot className="h-5 w-5 shrink-0 text-primary" />
                      <CardTitle className="text-lg">{agent.name}</CardTitle>
                      {agent.is_default ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-primary/10 px-2 py-0.5 text-xs font-medium text-primary">
                          <Star className="h-3 w-3" aria-hidden />
                          Default for chat
                        </span>
                      ) : null}
                    </div>
                  </div>
                  <div className="flex shrink-0 gap-1">
                    {canEdit && !agent.is_default ? (
                      <Button
                        variant="outline"
                        size="sm"
                        className="h-8"
                        disabled={setDefaultMutation.isPending}
                        onClick={(e) => {
                          e.stopPropagation()
                          setDefaultMutation.mutate(agent.id)
                        }}
                      >
                        Set default
                      </Button>
                    ) : null}
                    {canEdit && (
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8"
                        onClick={(e) => {
                          e.stopPropagation()
                        }}
                        asChild
                      >
                        <Link href={`/agents/${agent.id}/edit`}>
                          <Pencil className="h-4 w-4" />
                        </Link>
                      </Button>
                    )}
                  </div>
                </div>
                {agent.description && (
                  <CardDescription className="mt-2">
                    {agent.description}
                  </CardDescription>
                )}
              </CardHeader>
              <CardContent>
                <div className="space-y-2 text-sm">
                  <div className="flex items-center justify-between">
                    <span className="text-muted-foreground">Model:</span>
                    <span className="font-medium">
                      {agent.model_ref?.connection?.name
                        ? `${agent.model_ref.connection.name} / ${agent.model_ref.name}`
                        : agent.model_ref_id}
                    </span>
                  </div>
                  {agent.tools && agent.tools.length > 0 && (
                    <div className="flex items-center justify-between">
                      <span className="text-muted-foreground">Tools:</span>
                      <span className="font-medium">{agent.tools.length}</span>
                    </div>
                  )}
                  {agent.max_iterations && (
                    <div className="flex items-center justify-between">
                      <span className="text-muted-foreground">Max Iterations:</span>
                      <span className="font-medium">{agent.max_iterations}</span>
                    </div>
                  )}
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  )
}
