/** "just now", "5 minutes ago", "3 days ago"; falls back to a date after 30 days. */
export function relativeTime(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return "never"
  const then = new Date(iso)
  if (Number.isNaN(then.getTime())) return "never"
  const sec = Math.max(0, Math.round((now.getTime() - then.getTime()) / 1000))
  if (sec < 60) return "just now"
  const units: [number, string][] = [
    [60, "minute"],
    [3600, "hour"],
    [86400, "day"],
  ]
  if (sec < 86400 * 30) {
    let label = "minute"
    let size = 60
    for (const [s, l] of units) {
      if (sec >= s) {
        size = s
        label = l
      }
    }
    const n = Math.floor(sec / size)
    return `${n} ${label}${n === 1 ? "" : "s"} ago`
  }
  return then.toLocaleDateString()
}
