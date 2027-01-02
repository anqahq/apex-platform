"use client"

import { Webhook } from "lucide-react"
import { WebhooksCard } from "@/components/settings/WebhooksCard"
import { PermissionGate } from "@/components/auth/PermissionGate"
import { NeedsPermission } from "@/components/auth/NeedsPermission"

export default function WebhooksPage() {
  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Webhook className="h-6 w-6 text-primary" />
        <div>
          <h1 className="text-3xl font-bold">Webhooks</h1>
          <p className="text-muted-foreground">
            Receive signed HTTP POST notifications for platform events
          </p>
        </div>
      </div>

      <PermissionGate
        permission="org:manage"
        fallback={<NeedsPermission permission="org:manage" what="manage webhooks" />}
      >
        <WebhooksCard />
      </PermissionGate>
    </div>
  )
}
