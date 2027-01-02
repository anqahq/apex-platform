"use client"

import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { ScrollText, ChevronDown, ChevronRight, Download } from "lucide-react"
import { auditLogsApi, AuditLogEntry, AuditLogFilters } from "@/lib/api/audit-logs"
import { PermissionGate } from "@/components/auth/PermissionGate"
import { NeedsPermission } from "@/components/auth/NeedsPermission"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

const PAGE_SIZE = 50

const RESOURCE_TYPES = [
  "agent", "knowledge_base", "document", "tool", "connection",
  "member", "api_key", "sso_config", "eval_run", "webhook",
]

function PayloadDiff({ payload }: { payload: Record<string, unknown> | null }) {
  if (!payload) return <span className="text-muted-foreground text-xs">—</span>
  return (
    <pre className="text-xs bg-muted rounded p-2 overflow-auto max-h-48 whitespace-pre-wrap">
      {JSON.stringify(payload, null, 2)}
    </pre>
  )
}

function AuditRow({ row }: { row: AuditLogEntry }) {
  const [expanded, setExpanded] = useState(false)
  return (
    <>
      <tr
        className="border-b cursor-pointer hover:bg-muted/50 transition-colors"
        onClick={() => setExpanded((v) => !v)}
      >
        <td className="px-3 py-2 w-6">
          {expanded
            ? <ChevronDown className="h-4 w-4 text-muted-foreground" />
            : <ChevronRight className="h-4 w-4 text-muted-foreground" />}
        </td>
        <td className="px-3 py-2 text-xs whitespace-nowrap">
          {new Date(row.created_at).toLocaleString()}
        </td>
        <td className="px-3 py-2 text-xs">{row.user_email}</td>
        <td className="px-3 py-2">
          <span className="font-mono text-xs bg-muted px-1.5 py-0.5 rounded">
            {row.action}
          </span>
        </td>
        <td className="px-3 py-2 text-xs">{row.resource_type}</td>
        <td className="px-3 py-2 text-xs font-mono text-muted-foreground">
          {row.resource_id ?? "—"}
        </td>
        <td className="px-3 py-2 text-xs text-muted-foreground">
          {row.ip_address ?? "—"}
        </td>
      </tr>
      {expanded && (
        <tr className="border-b bg-muted/30">
          <td colSpan={7} className="px-8 py-3 space-y-2">
            {row.user_agent && (
              <p className="text-xs text-muted-foreground">
                <span className="font-medium">User-Agent:</span> {row.user_agent}
              </p>
            )}
            <PayloadDiff payload={row.payload} />
          </td>
        </tr>
      )}
    </>
  )
}

export default function AuditLogsPage() {
  return (
    <PermissionGate
      permission="org:manage"
      fallback={<NeedsPermission permission="org:manage" what="view audit logs" />}
    >
      <AuditLogs />
    </PermissionGate>
  )
}

function AuditLogs() {
  const [filters, setFilters] = useState<AuditLogFilters>({ limit: PAGE_SIZE, offset: 0 })
  const [page, setPage] = useState(0)

  const { data: actionsData } = useQuery({
    queryKey: ["audit-actions"],
    queryFn: () => auditLogsApi.listActions().then((r) => r.data),
  })

  const { data, isLoading, error } = useQuery({
    queryKey: ["audit-logs", filters, page],
    queryFn: () => auditLogsApi.list({ ...filters, offset: page * PAGE_SIZE }).then((r) => r.data),
  })

  const totalPages = data ? Math.ceil(data.total / PAGE_SIZE) : 0

  function handleExport() {
    window.open(`/api/v1${auditLogsApi.exportCsv(filters)}`, "_blank")
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <ScrollText className="h-6 w-6 text-primary" />
          <div>
            <h1 className="text-3xl font-bold">Audit Logs</h1>
            <p className="text-muted-foreground">
              Immutable record of administrative actions in your organization
            </p>
          </div>
        </div>
        <Button variant="outline" size="sm" onClick={handleExport}>
          <Download className="h-4 w-4 mr-2" />
          Export CSV
        </Button>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap gap-3">
        <select
          className="h-9 rounded-md border border-input bg-background px-3 py-1 text-sm shadow-sm focus:outline-none focus:ring-1 focus:ring-ring"
          value={filters.action ?? ""}
          onChange={(e) => {
            setPage(0)
            setFilters((f) => ({ ...f, action: e.target.value || undefined }))
          }}
        >
          <option value="">All actions</option>
          {actionsData?.actions.map((a) => (
            <option key={a} value={a}>{a}</option>
          ))}
        </select>

        <select
          className="h-9 rounded-md border border-input bg-background px-3 py-1 text-sm shadow-sm focus:outline-none focus:ring-1 focus:ring-ring"
          value={filters.resource_type ?? ""}
          onChange={(e) => {
            setPage(0)
            setFilters((f) => ({ ...f, resource_type: e.target.value || undefined }))
          }}
        >
          <option value="">All resources</option>
          {RESOURCE_TYPES.map((r) => (
            <option key={r} value={r}>{r}</option>
          ))}
        </select>

        <Input
          type="datetime-local"
          className="w-52"
          onChange={(e) => {
            setPage(0)
            setFilters((f) => ({ ...f, start: e.target.value || undefined }))
          }}
        />
        <Input
          type="datetime-local"
          className="w-52"
          onChange={(e) => {
            setPage(0)
            setFilters((f) => ({ ...f, end: e.target.value || undefined }))
          }}
        />
      </div>

      {isLoading && (
        <div className="text-muted-foreground text-sm py-8 text-center">Loading…</div>
      )}
      {error && (
        <div className="text-destructive text-sm py-4">
          Failed to load audit logs. Check that you have org-admin access.
        </div>
      )}

      {data && (
        <>
          <div className="rounded-md border overflow-hidden">
            <table className="w-full text-sm">
              <thead className="bg-muted/50 text-muted-foreground">
                <tr>
                  <th className="w-6" />
                  <th className="px-3 py-2 text-left font-medium">Time</th>
                  <th className="px-3 py-2 text-left font-medium">Actor</th>
                  <th className="px-3 py-2 text-left font-medium">Action</th>
                  <th className="px-3 py-2 text-left font-medium">Resource</th>
                  <th className="px-3 py-2 text-left font-medium">Resource ID</th>
                  <th className="px-3 py-2 text-left font-medium">IP</th>
                </tr>
              </thead>
              <tbody>
                {data.items.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="text-center text-muted-foreground py-8">
                      No audit log entries found.
                    </td>
                  </tr>
                ) : (
                  data.items.map((row) => <AuditRow key={row.id} row={row} />)
                )}
              </tbody>
            </table>
          </div>

          <div className="flex items-center justify-between text-sm text-muted-foreground">
            <span>{data.total} total entries</span>
            <div className="flex items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={page === 0}
                onClick={() => setPage((p) => p - 1)}
              >
                Previous
              </Button>
              <span className="px-2">
                Page {page + 1} of {Math.max(totalPages, 1)}
              </span>
              <Button
                variant="outline"
                size="sm"
                disabled={page + 1 >= totalPages}
                onClick={() => setPage((p) => p + 1)}
              >
                Next
              </Button>
            </div>
          </div>
        </>
      )}
    </div>
  )
}
