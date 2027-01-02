import { probeApi } from "@/lib/api/health"
import { resolveApiBase } from "@/lib/api/proxy"

export const dynamic = "force-dynamic"
export const runtime = "nodejs"

export const GET = () => probeApi(resolveApiBase(process.env), "/health/ready")
