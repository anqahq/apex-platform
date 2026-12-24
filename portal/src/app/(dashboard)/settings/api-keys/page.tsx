"use client"

import { KeyRound } from "lucide-react"
import { ApiKeysCard } from "@/components/settings/ApiKeysCard"

export default function ApiKeysPage() {
  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <KeyRound className="h-6 w-6 text-primary" />
        <div>
          <h1 className="text-3xl font-bold">API Keys</h1>
          <p className="text-muted-foreground">
            Org-scoped credentials for programmatic control-plane access
          </p>
        </div>
      </div>

      <ApiKeysCard />
    </div>
  )
}
