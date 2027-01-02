const HOP_BY_HOP = [
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
  "host",
  "content-length",
  "content-encoding",
]

export const DEFAULT_API_INTERNAL_URL = "http://apex:8000"

export function buildUpstreamUrl(base: string, path: string[], search: string): string {
  const root = base.replace(/\/+$/, "")
  const tail = path.map(encodeURIComponent).join("/")
  return `${root}/api/v1/${tail}${search}`
}

export function forwardHeaders(headers: Headers, drop: string[] = HOP_BY_HOP): Headers {
  const out = new Headers(headers)
  drop.forEach((name) => out.delete(name))
  return out
}
