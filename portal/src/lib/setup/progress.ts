export type SetupFacts = {
  modelCount: number
  agentCount: number
  chatted: boolean
  suiteCount: number
}

export type SetupStepId = "model" | "agent" | "chat" | "suite"

export type SetupStep = { id: SetupStepId; done: boolean }

export const WIZARD_STEPS: readonly SetupStepId[] = ["model", "agent", "chat"]

export const FIRST_CHAT_KEY = "apex_first_chat_done"

export function setupSteps(f: SetupFacts): SetupStep[] {
  const agentDone = f.agentCount > 0
  return [
    { id: "model", done: f.modelCount > 0 || agentDone },
    { id: "agent", done: agentDone },
    { id: "chat", done: f.chatted },
    { id: "suite", done: f.suiteCount > 0 },
  ]
}

/** Index in the wizard of the first step that is not done, or the last one when all are. */
export function firstOpenWizardStep(f: SetupFacts): number {
  const done = setupSteps(f).filter((s) => WIZARD_STEPS.includes(s.id))
  const i = done.findIndex((s) => !s.done)
  return i === -1 ? done.length - 1 : i
}

export const needsSetup = (f: Pick<SetupFacts, "agentCount">): boolean => f.agentCount === 0
