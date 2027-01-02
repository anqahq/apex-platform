import type { CheckItem } from "@/lib/types/check"

const CHECK_NOTE = /check:([0-9a-f-]{36})/i

export const checkNote = (checkId: string) => `shipped draft (check:${checkId})`

export const checkIdFromNote = (note: string | null | undefined): string | null =>
  note?.match(CHECK_NOTE)?.[1] ?? null

/** Regressions first (worst drop first), then errored items, then the rest by label. */
export function sortCheckItems(items: CheckItem[]): CheckItem[] {
  const rank = (i: CheckItem) => (i.regressed ? 0 : i.errored ? 1 : 2)
  return [...items].sort(
    (a, b) =>
      rank(a) - rank(b) ||
      (a.delta ?? 0) - (b.delta ?? 0) ||
      a.label.localeCompare(b.label),
  )
}

export const formatScore = (v: number | null | undefined) => (v == null ? "—" : v.toFixed(2))

export const formatDelta = (v: number | null | undefined) =>
  v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(2)}`
