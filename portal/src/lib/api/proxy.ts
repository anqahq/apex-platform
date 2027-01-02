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
  "expect",
]

/** Client-chosen address headers: the API must never see them through the portal. */
const CLIENT_ADDRESS_HEADERS = ["x-forwarded-for", "forwarded", "x-real-ip"]

const API_PREFIX = "/api/v1/"

export const DEFAULT_API_INTERNAL_URL = "http://apex:8000"
export const DEV_API_INTERNAL_URL = "http://localhost:8000"

export const BAD_GATEWAY_BODY = JSON.stringify({ detail: "Bad gateway" })

export function resolveApiBase(env: { APEX_API_INTERNAL_URL?: string; NODE_ENV?: string }): string {
  if (env.APEX_API_INTERNAL_URL) return env.APEX_API_INTERNAL_URL
  return env.NODE_ENV === "production" ? DEFAULT_API_INTERNAL_URL : DEV_API_INTERNAL_URL
}

function safeDecode(segment: string): string | null {
  try {
    return decodeURIComponent(segment)
  } catch {
    return null
  }
}

export function isSafeSegment(segment: string): boolean {
  const decoded = safeDecode(segment)
  if (decoded === null || decoded === "" || decoded === "." || decoded === "..") return false
  return !/[/\\]/.test(decoded)
}

/** Upstream URL for a proxied path, or null when the path could escape /api/v1/. */
export function buildUpstreamUrl(base: string, path: string[], search: string): string | null {
  if (!path.every(isSafeSegment)) return null
  const root = base.replace(/\/+$/, "")
  const url = `${root}/api/v1/${path.map(encodeURIComponent).join("/")}${search}`
  try {
    return new URL(url).pathname.startsWith(API_PREFIX) ? url : null
  } catch {
    return null
  }
}

function connectionTokens(headers: Headers): string[] {
  return (headers.get("connection") ?? "")
    .split(",")
    .map((token) => token.trim().toLowerCase())
    .filter(Boolean)
}

export function forwardHeaders(headers: Headers, drop: string[] = HOP_BY_HOP): Headers {
  const out = new Headers(headers)
  const named = connectionTokens(headers)
  drop.forEach((name) => out.delete(name))
  named.forEach((name) => out.delete(name))
  return out
}

/** Redirects to the internal API base become relative, so the browser stays on the portal origin. */
export function rewriteLocation(location: string | null, base: string): string | null {
  if (!location) return location
  const root = base.replace(/\/+$/, "")
  if (location === root) return "/"
  return location.startsWith(`${root}/`) ? location.slice(root.length) : location
}

export const forwardRequestHeaders = (headers: Headers): Headers =>
  forwardHeaders(headers, [...HOP_BY_HOP, ...CLIENT_ADDRESS_HEADERS])
