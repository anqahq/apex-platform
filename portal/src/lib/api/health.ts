const PROBE_TIMEOUT_MS = 3000

const json = (status: number, body: { status: string }) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store" },
  })

/** Readiness through the published port: 200 only when the API's own probe answers 2xx. Details stay internal. */
export async function probeApi(base: string, path: "/health" | "/health/ready"): Promise<Response> {
  try {
    const upstream = await fetch(`${base.replace(/\/+$/, "")}${path}`, {
      cache: "no-store",
      signal: AbortSignal.timeout(PROBE_TIMEOUT_MS),
    })
    return upstream.ok ? json(200, { status: "ok" }) : json(503, { status: "unavailable" })
  } catch {
    return json(503, { status: "unavailable" })
  }
}
