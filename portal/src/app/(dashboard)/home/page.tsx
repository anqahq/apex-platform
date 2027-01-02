"use client"

import { useEffect } from "react"
import Link from "next/link"
import { useRouter } from "next/navigation"
import { CheckCircle2, Circle, Loader2 } from "lucide-react"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { usePermissions } from "@/lib/hooks/usePermissions"
import { needsSetup, setupSteps, type SetupStepId } from "@/lib/setup/progress"
import { EVALUATION_READ } from "@/lib/permissions"
import { useSetupFacts } from "@/lib/setup/useSetupFacts"

const ITEMS: Record<SetupStepId, { title: string; href: string; cta: string }> = {
  model: { title: "Connect a model", href: "/models", cta: "Models" },
  agent: { title: "Create an agent", href: "/agents", cta: "Agents" },
  chat: { title: "Have a first chat", href: "/test-agent", cta: "Try your agent" },
  suite: { title: "Create a first test suite", href: "/evaluation", cta: "Evaluation" },
}

export default function HomePage() {
  const router = useRouter()
  const { hasPermission, hasAnyPermission } = usePermissions()
  const { facts, isLoading } = useSetupFacts()
  const redirect = !isLoading && needsSetup(facts) && hasPermission("connections:manage")

  useEffect(() => {
    if (redirect) router.replace("/setup")
  }, [redirect, router])

  if (isLoading || redirect) {
    return <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" aria-label="Loading" />
  }

  const canReadEvaluation = hasAnyPermission(EVALUATION_READ)
  const steps = setupSteps(facts).filter((s) => s.id !== "suite" || canReadEvaluation)
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="text-3xl font-bold">Home</h1>
        <p className="text-muted-foreground">
          {steps.every((s) => s.done) ? "Everything is set up." : "Next steps to get the most out of Apex."}
        </p>
      </div>
      <Card>
        <CardHeader>
          <CardTitle className="text-lg">Checklist</CardTitle>
          <CardDescription>
            {steps.filter((s) => s.done).length} of {steps.length} done
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {steps.map((s) => (
            <div key={s.id} className="flex items-center gap-3">
              {s.done ? (
                <CheckCircle2 className="h-5 w-5 text-green-600" aria-hidden />
              ) : (
                <Circle className="h-5 w-5 text-muted-foreground" aria-hidden />
              )}
              <span className="flex-1">{ITEMS[s.id].title}</span>
              <Link href={ITEMS[s.id].href} className="text-sm text-primary hover:underline">
                {ITEMS[s.id].cta}
              </Link>
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  )
}
