"use client"

import { useCallback, useEffect, useMemo, useState } from "react"
import Link from "next/link"
import { useQuery } from "@tanstack/react-query"
import { connectionsApi } from "@/lib/api/connections"
import { knowledgeApi } from "@/lib/api/knowledge"
import { agentsApi } from "@/lib/api/agents"
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { CheckCircle2, ChevronLeft, ChevronRight, Circle, Loader2 } from "lucide-react"
import { ConnectionForm } from "@/components/connections/ConnectionForm"
import { usePermissions } from "@/lib/hooks/usePermissions"
import type { Connection } from "@/lib/types/model"
import type { KnowledgeBase } from "@/lib/types/knowledge"
import type { Agent } from "@/lib/types/agent"
import { cn } from "@/lib/utils/cn"

const STEP5_ACK_KEY = "apex_setup_step5_ack"

function canOpenStep(stepIndex: number, done: boolean[]): boolean {
  for (let j = 0; j < stepIndex; j++) {
    if (!done[j]) return false
  }
  return true
}

export function OnboardingWizard() {
  const { hasPermission } = usePermissions()
  const canInvite = hasPermission("org:members")
  const canManageConnections = hasPermission("connections:manage")

  const [activeStep, setActiveStep] = useState(0)
  const [step5Ack, setStep5Ack] = useState(false)

  useEffect(() => {
    if (typeof window === "undefined") return
    setStep5Ack(localStorage.getItem(STEP5_ACK_KEY) === "1")
  }, [])

  const { data: connections = [], isLoading: l1 } = useQuery({
    queryKey: ["connections"],
    queryFn: async () => {
      const r = await connectionsApi.list()
      return r.data as Connection[]
    },
  })
  const { data: kbs = [], isLoading: l2 } = useQuery({
    queryKey: ["knowledge-bases"],
    queryFn: async () => {
      const r = await knowledgeApi.listKnowledgeBases()
      return r.data as KnowledgeBase[]
    },
  })
  const { data: agents = [], isLoading: l3 } = useQuery({
    queryKey: ["agents"],
    queryFn: async () => {
      const r = await agentsApi.list()
      return r.data as Agent[]
    },
  })

  const isLoading = l1 || l2 || l3

  const step1Done = connections.length > 0
  const step2Done = kbs.length > 0
  const step3Done = agents.length > 0
  const step4Done = agents.some((a) => (a.knowledge_base_ids?.length ?? 0) > 0)

  const done = useMemo(() => {
    const step5Complete = canInvite
      ? step5Ack
      : step1Done && step2Done && step3Done && step4Done
    return [step1Done, step2Done, step3Done, step4Done, step5Complete]
  }, [step1Done, step2Done, step3Done, step4Done, canInvite, step5Ack])

  const firstAgent = agents[0]

  const steps = useMemo(
    () => [
      {
        num: 1,
        title: "Connect a model provider",
        description:
          "Pick a provider and paste its API key so your assistant has a model to run on.",
        href: "/connections",
        cta: "Add connection",
      },
      {
        num: 2,
        title: "Upload your documents",
        description:
          "Create a knowledge base and upload documents. Your assistant will search these when answering questions.",
        href: "/knowledge",
        cta: "Go to Knowledge",
      },
      {
        num: 3,
        title: "Name your assistant",
        description: "Create an agent, give it a name, and set its system prompt.",
        href: "/agents/new",
        cta: "Create agent",
      },
      {
        num: 4,
        title: "Configure the assistant",
        description: "Edit your agent and attach the knowledge bases it should search.",
        href: firstAgent ? `/agents/${firstAgent.id}/edit` : "/agents",
        cta: firstAgent ? "Open agent settings" : "Go to Agents",
      },
      {
        num: 5,
        title: "Invite your team",
        description:
          "Send invite links so teammates get chat-only access. They choose a password and land on chat.",
        href: null as string | null,
        cta: null as string | null,
      },
    ],
    [firstAgent]
  )

  const allComplete = done.every(Boolean)

  useEffect(() => {
    if (!canOpenStep(activeStep, done)) {
      const fallback = done.findIndex((d) => !d)
      const target = fallback === -1 ? 0 : Math.max(0, fallback)
      setActiveStep(target)
    }
  }, [activeStep, done])

  const goNext = useCallback(() => {
    setActiveStep((s) => Math.min(s + 1, steps.length - 1))
  }, [steps.length])

  const goPrev = useCallback(() => {
    setActiveStep((s) => Math.max(s - 1, 0))
  }, [])

  const markStep5Complete = useCallback(() => {
    localStorage.setItem(STEP5_ACK_KEY, "1")
    setStep5Ack(true)
  }, [])

  if (isLoading) {
    return (
      <div className="flex items-center gap-2 text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
        Loading setup…
      </div>
    )
  }

  return (
    <div className="mx-auto max-w-4xl space-y-8">
      <div>
        <h1 className="text-3xl font-bold">Setup</h1>
        <p className="text-muted-foreground">
          Complete each step in order. Later steps stay locked until the previous ones are done.
        </p>
      </div>

      <ol
        className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5"
        aria-label="Setup progress"
      >
        {steps.map((step, i) => {
          const open = canOpenStep(i, done)
          const isDone = done[i]
          const isActive = i === activeStep
          return (
            <li key={step.num} className="min-w-0">
              <button
                type="button"
                disabled={!open}
                onClick={() => open && setActiveStep(i)}
                className={cn(
                  "flex h-full w-full min-h-[5.5rem] flex-col items-center justify-start gap-2 rounded-lg border border-transparent px-2 py-3 text-center transition-colors",
                  open && !isDone && "hover:bg-muted hover:border-border",
                  !open && "cursor-not-allowed opacity-50",
                  isActive && open && "border-primary/40 bg-primary/10 ring-1 ring-primary/25"
                )}
              >
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border bg-background shadow-sm">
                  {isDone ? (
                    <CheckCircle2 className="h-5 w-5 text-green-600" aria-hidden />
                  ) : (
                    <span
                      className={cn(
                        "text-xs font-semibold tabular-nums",
                        isActive ? "text-primary" : "text-muted-foreground"
                      )}
                    >
                      {step.num}
                    </span>
                  )}
                </span>
                <span className="w-full break-words text-xs font-medium leading-snug text-foreground sm:text-[13px]">
                  {step.title}
                </span>
              </button>
            </li>
          )
        })}
      </ol>

      {allComplete ? (
        <Card className="border-green-500/50 bg-green-50 dark:bg-green-950/20">
          <CardContent className="flex flex-col gap-3 pt-6 sm:flex-row sm:items-center">
            <CheckCircle2 className="h-10 w-10 shrink-0 text-green-600" aria-hidden />
            <div>
              <p className="font-semibold text-green-800 dark:text-green-300">You&apos;re set up</p>
              <p className="text-sm text-muted-foreground">
                Your assistant has a model, knowledge, and team invites are underway. You can revisit any step from the
                sidebar.
              </p>
            </div>
            <Button variant="outline" className="sm:ml-auto shrink-0" asChild>
              <Link href="/home">Go to home</Link>
            </Button>
          </CardContent>
        </Card>
      ) : null}

      {!allComplete ? (
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              <span>
                Step {activeStep + 1} of {steps.length}
              </span>
              {done[activeStep] ? (
                <span className="rounded-full bg-green-500/15 px-2 py-0.5 font-medium text-green-700 dark:text-green-400">
                  Complete
                </span>
              ) : (
                <span className="rounded-full bg-amber-500/15 px-2 py-0.5 font-medium text-amber-800 dark:text-amber-200">
                  Action needed
                </span>
              )}
            </div>
            <CardTitle className="text-xl">{steps[activeStep].title}</CardTitle>
            <CardDescription className="text-base">{steps[activeStep].description}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {!canOpenStep(activeStep, done) ? (
              <p className="text-sm text-muted-foreground">
                Finish the earlier steps first — this step depends on them.
              </p>
            ) : null}
            {activeStep === 0 && canManageConnections && !done[0] ? (
              <ConnectionForm mode="create" onSaved={goNext} />
            ) : null}
            {activeStep === 0 && canManageConnections && done[0] ? (
              <p className="text-sm text-green-700 dark:text-green-400">
                A model provider is connected. Manage keys on the Connections page.
              </p>
            ) : null}
            {activeStep === 4 && canInvite && !step5Ack ? (
              <div className="flex flex-wrap gap-2">
                <Button asChild>
                  <Link href="/team">Open Team invites</Link>
                </Button>
                <Button variant="outline" type="button" onClick={markStep5Complete}>
                  I&apos;ve sent invites — mark done
                </Button>
              </div>
            ) : null}
            {activeStep === 4 && canInvite && step5Ack ? (
              <p className="text-sm text-green-700 dark:text-green-400">Team invites are marked complete.</p>
            ) : null}
            {activeStep === 4 && !canInvite ? (
              <p className="text-sm text-muted-foreground">
                Only organization admins can send invites. This step is skipped for your role — setup completes after
                step 4.
              </p>
            ) : null}
          </CardContent>
          <CardFooter className="flex flex-col gap-3 border-t pt-6 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex gap-2">
              <Button type="button" variant="outline" size="sm" onClick={goPrev} disabled={activeStep === 0}>
                <ChevronLeft className="mr-1 h-4 w-4" />
                Back
              </Button>
              {activeStep < steps.length - 1 && done[activeStep] ? (
                <Button type="button" size="sm" onClick={goNext}>
                  Next step
                  <ChevronRight className="ml-1 h-4 w-4" />
                </Button>
              ) : null}
            </div>
            {steps[activeStep].href && !done[activeStep] && !(activeStep === 0 && canManageConnections) ? (
              <Button size="sm" asChild className="w-full sm:w-auto">
                <Link href={steps[activeStep].href!}>{steps[activeStep].cta}</Link>
              </Button>
            ) : null}
            {steps[activeStep].href && done[activeStep] && activeStep < 4 ? (
              <Button size="sm" variant="secondary" asChild className="w-full sm:w-auto">
                <Link href={steps[activeStep].href!}>Open again</Link>
              </Button>
            ) : null}
            {activeStep === 4 && canInvite && done[activeStep] ? (
              <Button size="sm" variant="secondary" asChild className="w-full sm:w-auto">
                <Link href="/team">Open Team again</Link>
              </Button>
            ) : null}
          </CardFooter>
        </Card>
      ) : null}

      {!allComplete ? (
        <Card className="border-dashed">
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">Full checklist</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-sm">
            {steps.map((s, i) => (
              <div key={s.num} className="flex items-start gap-2">
                {done[i] ? (
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-green-600" aria-hidden />
                ) : (
                  <Circle className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />
                )}
                <div>
                  <span className="font-medium">{s.title}</span>
                  {!canOpenStep(i, done) ? (
                    <span className="ml-2 text-xs text-muted-foreground">(locked)</span>
                  ) : null}
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      ) : null}
    </div>
  )
}
