import { NextRequest } from "next/server"

import { buildUpstreamUrl, DEFAULT_API_INTERNAL_URL, forwardHeaders } from "@/lib/api/proxy"

export const dynamic = "force-dynamic"
export const runtime = "nodejs"

async function proxy(request: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  const { path } = await params
  const base = process.env.APEX_API_INTERNAL_URL || DEFAULT_API_INTERNAL_URL
  const url = buildUpstreamUrl(base, path, request.nextUrl.search)
  const hasBody = request.method !== "GET" && request.method !== "HEAD"

  const upstream = await fetch(url, {
    method: request.method,
    headers: forwardHeaders(request.headers),
    body: hasBody ? request.body : undefined,
    redirect: "manual",
    cache: "no-store",
    ...(hasBody ? { duplex: "half" } : {}),
  } as RequestInit)

  return new Response(upstream.body, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers: forwardHeaders(upstream.headers),
  })
}

export { proxy as GET, proxy as POST, proxy as PUT, proxy as PATCH, proxy as DELETE, proxy as OPTIONS, proxy as HEAD }
