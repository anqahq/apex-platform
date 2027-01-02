"use client"

import { useEffect, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { agentsApi } from "@/lib/api/agents"
import { evaluationApi } from "@/lib/api/evaluation"
import { modelRefsApi } from "@/lib/api/model-refs"
import type { ModelRef } from "@/lib/types/model"
import type { Agent } from "@/lib/types/agent"
import { usePermissions } from "@/lib/hooks/usePermissions"
import { EVALUATION_READ } from "@/lib/permissions"
import { FIRST_CHAT_KEY, type SetupFacts } from "./progress"

export function useSetupFacts(): {
  facts: SetupFacts
  modelRefs: ModelRef[]
  agents: Agent[]
  isLoading: boolean
  markChatted: () => void
} {
  const canReadEvaluation = usePermissions().hasAnyPermission(EVALUATION_READ)
  const [chatted, setChatted] = useState(false)
  useEffect(() => {
    setChatted(localStorage.getItem(FIRST_CHAT_KEY) === "1")
  }, [])

  const models = useQuery({ queryKey: ["model-refs"], queryFn: async () => (await modelRefsApi.list()).data })
  const agents = useQuery({ queryKey: ["agents"], queryFn: async () => (await agentsApi.list()).data })
  const suites = useQuery({
    queryKey: ["test-suites", "count"],
    queryFn: async () => (await evaluationApi.listTestSuites({ limit: 1 })).data,
    retry: false,
    enabled: canReadEvaluation,
  })

  return {
    facts: {
      modelCount: models.data?.length ?? 0,
      agentCount: agents.data?.length ?? 0,
      chatted,
      suiteCount: suites.data?.total ?? 0,
    },
    modelRefs: models.data ?? [],
    agents: agents.data ?? [],
    isLoading: models.isLoading || agents.isLoading,
    markChatted: () => setChatted(true),
  }
}
