import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query"
import { knowledgeApi } from "@/lib/api/knowledge"
import { packsApi, type PackInstallResult } from "@/lib/api/packs"
import { evaluationApi } from "@/lib/api/evaluation"

export function usePacks() {
  return useQuery({ queryKey: ["packs"], queryFn: packsApi.list, staleTime: 5 * 60 * 1000 })
}

export function useInstallPack() {
  const queryClient = useQueryClient()
  return useMutation<PackInstallResult, unknown, string | File>({
    mutationFn: (source) =>
      typeof source === "string" ? packsApi.install(source) : packsApi.installZip(source),
    onSuccess: () => {
      for (const key of ["agents", "knowledge-bases", "test-suites"])
        void queryClient.invalidateQueries({ queryKey: [key] })
    },
  })
}

export interface EmbeddingProgress {
  total: number
  ready: number
  failed: number
  done: boolean
}

/** Document ingestion status over the knowledge bases a pack created; polls until none is processing. */
export function useEmbeddingProgress(kbIds: string[]): EmbeddingProgress {
  const results = useQueries({
    queries: kbIds.map((kbId) => ({
      queryKey: ["documents", kbId],
      queryFn: () => knowledgeApi.listDocuments(kbId).then((res) => res.data),
      refetchInterval: (query: { state: { data?: { status?: string }[] } }) =>
        query.state.data === undefined || query.state.data.some((d) => d.status === "processing")
          ? 2_000
          : false,
    })),
  })
  const docs = results.flatMap((r) => r.data ?? [])
  const ready = docs.filter((d) => d.status === "ready").length
  const failed = docs.filter((d) => d.status === "failed").length
  const loaded = results.every((r) => r.data !== undefined)
  return { total: docs.length, ready, failed, done: loaded && ready + failed === docs.length }
}

/** The test suite the pack created for this agent. */
export function usePackSuite(agentId: string) {
  return useQuery({
    queryKey: ["test-suites", "agent", agentId],
    queryFn: async () => {
      const res = await evaluationApi.listTestSuites({ limit: 500 })
      return res.data.items.find((s) => s.agent_id === agentId) ?? null
    },
  })
}
