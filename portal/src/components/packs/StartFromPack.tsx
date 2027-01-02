"use client"

import { useRef } from "react"
import Link from "next/link"
import { useRouter } from "next/navigation"
import { useMutation } from "@tanstack/react-query"
import { CheckCircle2, Loader2, Package, Upload } from "lucide-react"
import { evaluationApi } from "@/lib/api/evaluation"
import { apiErrorMessage } from "@/lib/api/connections"
import { packErrorTitle, type PackInstallResult, type PackSummary } from "@/lib/api/packs"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { useEmbeddingProgress, useInstallPack, usePackSuite, usePacks } from "@/lib/hooks/usePacks"
import { usePermissions } from "@/lib/hooks/usePermissions"

function ErrorBox({ title, message }: { title: string; message: string }) {
  return (
    <div role="alert" className="rounded-md border border-destructive/40 p-3 text-sm text-destructive">
      <p className="font-medium">{title}</p>
      <p>{message}</p>
    </div>
  )
}

function PackCard({ pack, canInstall, busy, onInstall }: { pack: PackSummary; canInstall: boolean; busy: boolean; onInstall: () => void }) {
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="flex items-center gap-2 text-base">
          <Package className="h-4 w-4" aria-hidden />
          {pack.agent_name}
        </CardTitle>
        <CardDescription>{pack.description}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <p className="text-xs text-muted-foreground">
          {pack.documents} documents, {pack.cases} test cases
        </p>
        <Button size="sm" disabled={!canInstall || busy} onClick={onInstall}>
          Install {pack.name}
        </Button>
      </CardContent>
    </Card>
  )
}

function InstalledPanel({ result }: { result: PackInstallResult }) {
  const router = useRouter()
  const progress = useEmbeddingProgress(Object.values(result.knowledge_base_ids))
  const suite = usePackSuite(result.agent_id)
  const { hasPermission } = usePermissions()
  const run = useMutation({
    mutationFn: async () => (await evaluationApi.runTestSuite(suite.data!.id, {})).data.run_id,
    onSuccess: (runId) => router.push(`/evaluation/${runId}`),
  })
  const ready = progress.done && progress.failed === 0

  return (
    <Card className="border-green-500/50">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <CheckCircle2 className="h-5 w-5 text-green-600" aria-hidden />
          {result.agent_name} is installed
        </CardTitle>
        <CardDescription>
          {progress.done
            ? progress.failed > 0
              ? `${progress.failed} of ${progress.total} documents failed to embed. Check the knowledge base.`
              : `Knowledge ready: ${progress.ready} documents embedded.`
            : `Embedding documents: ${progress.ready} of ${progress.total || result.documents} ready…`}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {!progress.done ? <Loader2 className="h-4 w-4 animate-spin" aria-label="Embedding" /> : null}
        {run.isError ? <ErrorBox title="Could not start the test suite" message={apiErrorMessage(run.error)} /> : null}
        <div className="flex flex-wrap gap-2">
          <Button asChild>
            <Link href={`/agents/${result.agent_id}/edit`}>Open the agent</Link>
          </Button>
          <Button
            variant="outline"
            disabled={!ready || !suite.data || !hasPermission("agents:edit") || run.isPending}
            onClick={() => run.mutate()}
          >
            {run.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden /> : null}
            Run the test suite
          </Button>
        </div>
        {progress.done && !suite.isLoading && !suite.data ? (
          <p className="text-sm text-muted-foreground">This pack has no test suite.</p>
        ) : null}
      </CardContent>
    </Card>
  )
}

export function StartFromPack() {
  const { hasAllPermissions } = usePermissions()
  const canInstall = hasAllPermissions(["agents:create", "knowledge:create"])
  const { data: packs, isLoading, isError, error } = usePacks()
  const install = useInstallPack()
  const fileInput = useRef<HTMLInputElement>(null)

  if (install.data) return <InstalledPanel result={install.data} />

  return (
    <div className="space-y-4">
      {!canInstall ? (
        <p className="text-sm text-muted-foreground">Installing a pack needs permission to create agents and knowledge bases.</p>
      ) : null}
      {isLoading ? <Loader2 className="h-4 w-4 animate-spin" aria-label="Loading packs" /> : null}
      {isError ? <ErrorBox title="Could not load packs" message={apiErrorMessage(error)} /> : null}
      <div className="grid gap-3 sm:grid-cols-2">
        {(packs ?? []).map((p) => (
          <PackCard key={p.name} pack={p} canInstall={canInstall} busy={install.isPending} onInstall={() => install.mutate(p.name)} />
        ))}
      </div>
      <div>
        <input
          ref={fileInput}
          type="file"
          accept=".zip,application/zip"
          className="hidden"
          onChange={(e) => {
            const file = e.target.files?.[0]
            if (file) install.mutate(file)
            e.target.value = ""
          }}
        />
        <Button variant="outline" size="sm" disabled={!canInstall || install.isPending} onClick={() => fileInput.current?.click()}>
          <Upload className="mr-2 h-4 w-4" aria-hidden />
          Import pack (.zip)
        </Button>
      </div>
      {install.isPending ? (
        <p className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
          Installing…
        </p>
      ) : null}
      {install.isError ? <ErrorBox title={packErrorTitle(install.error)} message={apiErrorMessage(install.error)} /> : null}
    </div>
  )
}
