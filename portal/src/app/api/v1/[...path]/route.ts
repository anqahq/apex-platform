import { NextRequest } from "next/server"

import {
  BAD_GATEWAY_BODY,
  buildUpstreamUrl,
  forwardHeaders,
  forwardRequestHeaders,
  resolveApiBase,
  rewriteLocation,
} from "@/lib/api/proxy"

export const dynamic = "force-dynamic"
export const runtime = "nodejs"

const json = (status: number, body: string) =>
  new Response(body, { status, headers: { "content-type": "application/json" } })

async function proxy(request: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  const { path } = await params
  const base = resolveApiBase(process.env)
  const url = buildUpstreamUrl(base, path, request.nextUrl.search)
  if (!url) return json(404, JSON.stringify({ detail: "Not found" }))
  const hasBody = request.method !== "GET" && request.method !== "HEAD"

  let upstream: Response
  try {
    upstream = await fetch(url, {
      method: request.method,
      headers: forwardRequestHeaders(request.headers),
      body: hasBody ? request.body : undefined,
      redirect: "manual",
      cache: "no-store",
      signal: request.signal,
      ...(hasBody ? { duplex: "half" } : {}),
    } as RequestInit)
  } catch {
    return json(502, BAD_GATEWAY_BODY)
  }

  const headers = forwardHeaders(upstream.headers)
  const location = rewriteLocation(headers.get("location"), base)
  if (location) headers.set("location", location)

  return new Response(upstream.body, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers,
  })
}

export { proxy as GET, proxy as POST, proxy as PUT, proxy as PATCH, proxy as DELETE, proxy as OPTIONS, proxy as HEAD }
