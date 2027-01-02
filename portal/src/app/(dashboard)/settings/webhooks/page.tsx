"use client"

import { Webhook } from "lucide-react"
import { NeedsPermission } from "@/components/auth/NeedsPermission"
import { WebhooksCard } from "@/components/settings/WebhooksCard"
import { usePermissions } from "@/lib/hooks/usePermissions"

export default function WebhooksPage() {
  const canManage = usePermissions().hasPermission("org:manage")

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

      {canManage ? (
        <WebhooksCard />
      ) : (
        <NeedsPermission permission="org:manage" what="view or manage webhooks" />
      )}
    </div>
  )
}
