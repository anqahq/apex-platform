"use client"

import { useEffect, useState } from "react"
import Link from "next/link"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { CheckCircle2, Loader2 } from "lucide-react"
import { agentsApi } from "@/lib/api/agents"
import { apiErrorMessage } from "@/lib/api/connections"
import { ConnectionForm } from "@/components/connections/ConnectionForm"
import { StartFromPack } from "@/components/packs/StartFromPack"
import { SetupChat } from "@/components/setup/SetupChat"
import { NeedsPermission } from "@/components/auth/NeedsPermission"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { usePermissions } from "@/lib/hooks/usePermissions"
import { firstOpenWizardStep, setupSteps, WIZARD_STEPS } from "@/lib/setup/progress"
import { useSetupFacts } from "@/lib/setup/useSetupFacts"
import type { Agent } from "@/lib/types/agent"
import type { ModelRef } from "@/lib/types/model"
import { cn } from "@/lib/utils/cn"

const STEP_TITLES = ["Model", "Agent", "Try it"]

function AgentStep({ modelRefs, onCreated }: { modelRefs: ModelRef[]; onCreated: (a: Agent) => void }) {
  const queryClient = useQueryClient()
  const [name, setName] = useState("")
  const [instructions, setInstructions] = useState("You are a helpful assistant.")
  const [modelRefId, setModelRefId] = useState(modelRefs[0]?.id ?? "")
  const create = useMutation({
    mutationFn: async () =>
      (
        await agentsApi.create({
          name: name.trim(),
          model_ref_id: modelRefId,
          system_message: instructions.trim() || undefined,
          max_iterations: 10,
          config: {},
        })
      ).data,
    onSuccess: async (agent) => {
      await queryClient.invalidateQueries({ queryKey: ["agents"] })
      onCreated(agent)
    },
  })

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault()
        create.mutate()
      }}
    >
      <div className="space-y-2">
        <Label htmlFor="setup_agent_name">Name</Label>
        <Input id="setup_agent_name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g., Support assistant" />
      </div>
      <div className="space-y-2">
        <Label htmlFor="setup_agent_instructions">Instructions</Label>
        <Textarea id="setup_agent_instructions" rows={4} value={instructions} onChange={(e) => setInstructions(e.target.value)} />
      </div>
      {modelRefs.length > 1 ? (
        <div className="space-y-2">
          <Label htmlFor="setup_agent_model">Model</Label>
          <select
            id="setup_agent_model"
            className="h-10 w-full rounded-md border bg-background px-3 text-sm"
            value={modelRefId}
            onChange={(e) => setModelRefId(e.target.value)}
          >
            {modelRefs.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
        </div>
      ) : (
        <p className="text-sm text-muted-foreground">Model: {modelRefs[0]?.name}</p>
      )}
      {create.isError ? (
        <div role="alert" className="rounded-md border border-destructive/40 p-3 text-sm text-destructive">
          {apiErrorMessage(create.error, "Could not create the agent")}
        </div>
      ) : null}
      <Button type="submit" disabled={!name.trim() || !modelRefId || create.isPending}>
        {create.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
        Create agent
      </Button>
    </form>
  )
}

const OPTIONAL_CARDS = [
  { title: "Add knowledge", text: "Upload documents your agent can search when answering.", href: "/knowledge", cta: "Go to Knowledge" },
  { title: "Invite your team", text: "Send invite links so teammates get chat-only access.", href: "/team", cta: "Open Team" },
]

export function OnboardingWizard() {
  const { hasPermission } = usePermissions()
  const canManageConnections = hasPermission("connections:manage")
  const { facts, modelRefs, agents, isLoading, markChatted } = useSetupFacts()
  const [activeStep, setActiveStep] = useState<number | null>(null)
  const [showPacks, setShowPacks] = useState(false)

  useEffect(() => {
    if (!isLoading && activeStep === null) setActiveStep(firstOpenWizardStep(facts))
  }, [isLoading, activeStep, facts])

  if (isLoading || activeStep === null) {
    return (
      <div className="flex items-center gap-2 text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
        Loading setup…
      </div>
    )
  }

  const done = setupSteps(facts)
  const agent = agents[0]
  const next = () => setActiveStep((s) => Math.min((s ?? 0) + 1, WIZARD_STEPS.length - 1))
  const finished = WIZARD_STEPS.every((_, i) => done[i].done)

  return (
    <div className="mx-auto max-w-3xl space-y-8">
      <div>
        <h1 className="text-3xl font-bold">Set up your first agent</h1>
        <p className="text-muted-foreground">Three steps: a model, an agent, and a first chat.</p>
      </div>

      <ol className="grid grid-cols-3 gap-3" aria-label="Setup progress">
        {STEP_TITLES.map((title, i) => (
          <li key={title}>
            <button
              type="button"
              onClick={() => setActiveStep(i)}
              className={cn(
                "flex w-full flex-col items-center gap-2 rounded-lg border px-2 py-3 text-center text-sm font-medium hover:bg-muted",
                i === activeStep && "border-primary/40 bg-primary/10"
              )}
            >
              {done[i].done ? <CheckCircle2 className="h-5 w-5 text-green-600" aria-hidden /> : <span className="text-xs">{i + 1}</span>}
              {title}
            </button>
          </li>
        ))}
      </ol>

      <Card>
        <CardHeader>
          <CardTitle>
            {activeStep + 1}. {STEP_TITLES[activeStep]}
          </CardTitle>
          <CardDescription>
            {activeStep === 0 && "The model your agents run on."}
            {activeStep === 1 && "Give your agent a name and instructions."}
            {activeStep === 2 && "Talk to your agent right here."}
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {activeStep === 0 && done[0].done ? (
            <>
              <p className="text-sm text-green-700 dark:text-green-400">
                {modelRefs.length > 0 ? `Model ready: ${modelRefs.map((m) => m.name).join(", ")}.` : "A model is set up."}
              </p>
              <Button onClick={next}>Continue</Button>
            </>
          ) : null}
          {activeStep === 0 && !done[0].done ? (
            canManageConnections ? (
              <ConnectionForm mode="create" withModel onSaved={next} />
            ) : (
              <p className="text-sm text-muted-foreground">Ask an organization admin to connect a model provider.</p>
            )
          ) : null}
          {activeStep === 1 && agent ? (
            <>
              <p className="text-sm text-green-700 dark:text-green-400">Agent ready: {agent.name}.</p>
              <Button onClick={next}>Continue</Button>
            </>
          ) : null}
          {activeStep === 1 && !agent ? (
            !hasPermission("agents:edit") ? (
              <NeedsPermission permission="agents:edit" what="create an agent" />
            ) : modelRefs.length > 0 ? (
              <AgentStep modelRefs={modelRefs} onCreated={next} />
            ) : (
              <p className="text-sm text-muted-foreground">Set up a model first.</p>
            )
          ) : null}
          {activeStep === 2 ? (
            agent ? (
              <SetupChat agentId={agent.id} onReplied={markChatted} />
            ) : (
              <p className="text-sm text-muted-foreground">Create an agent first.</p>
            )
          ) : null}
        </CardContent>
      </Card>

      {done[0].done && (!agent || showPacks) ? (
        <Card>
          <CardHeader>
            <CardTitle>Start from a pack</CardTitle>
            <CardDescription>A ready-made agent with knowledge and a test suite, instead of building one by hand.</CardDescription>
          </CardHeader>
          <CardContent>
            {showPacks ? (
              <StartFromPack />
            ) : (
              <Button variant="outline" onClick={() => setShowPacks(true)}>
                Browse packs
              </Button>
            )}
          </CardContent>
        </Card>
      ) : null}

      {finished ? (
        <Card className="border-green-500/50 bg-green-50 dark:bg-green-950/20">
          <CardContent className="flex flex-col gap-3 pt-6 sm:flex-row sm:items-center">
            <CheckCircle2 className="h-8 w-8 shrink-0 text-green-600" aria-hidden />
            <p className="font-semibold text-green-800 dark:text-green-300">Your first agent works.</p>
            <Button className="sm:ml-auto" asChild>
              <Link href="/home">Go to home</Link>
            </Button>
          </CardContent>
        </Card>
      ) : null}

      {done[1].done ? (
        <div className="grid gap-3 sm:grid-cols-2">
          {OPTIONAL_CARDS.filter((c) => c.href !== "/team" || hasPermission("org:members")).map((c) => (
            <Card key={c.href} className="border-dashed">
              <CardHeader className="pb-2">
                <CardTitle className="text-base">{c.title} (optional)</CardTitle>
                <CardDescription>{c.text}</CardDescription>
              </CardHeader>
              <CardContent>
                <Button variant="outline" size="sm" asChild>
                  <Link href={c.href}>{c.cta}</Link>
                </Button>
              </CardContent>
            </Card>
          ))}
        </div>
      ) : null}
    </div>
  )
}
