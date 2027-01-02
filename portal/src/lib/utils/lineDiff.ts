export type DiffKind = "same" | "add" | "remove"

export interface DiffLine {
  kind: DiffKind
  text: string
}

const toLines = (text: string): string[] => (text === "" ? [] : text.split("\n"))

/** Line diff by longest common subsequence: pure, no dependencies. */
export function diffLines(before: string, after: string): DiffLine[] {
  const a = toLines(before)
  const b = toLines(after)
  const lcs: number[][] = Array.from({ length: a.length + 1 }, () =>
    new Array<number>(b.length + 1).fill(0),
  )
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      lcs[i][j] = a[i] === b[j] ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1])
    }
  }
  const out: DiffLine[] = []
  let i = 0
  let j = 0
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      out.push({ kind: "same", text: a[i] })
      i++
      j++
    } else if (lcs[i + 1][j] >= lcs[i][j + 1]) {
      out.push({ kind: "remove", text: a[i++] })
    } else {
      out.push({ kind: "add", text: b[j++] })
    }
  }
  a.slice(i).forEach((text) => out.push({ kind: "remove", text }))
  b.slice(j).forEach((text) => out.push({ kind: "add", text }))
  return out
}
