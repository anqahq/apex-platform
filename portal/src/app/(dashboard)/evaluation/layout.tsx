"use client"

import type { ReactNode } from "react"
import { NeedsPermission } from "@/components/auth/NeedsPermission"
import { usePermissions } from "@/lib/hooks/usePermissions"
import { EVALUATION_READ } from "@/lib/permissions"

export default function Layout({ children }: { children: ReactNode }) {
  const { hasAnyPermission } = usePermissions()
  return hasAnyPermission(EVALUATION_READ) ? (
    <>{children}</>
  ) : (
    <NeedsPermission permission="evaluation:read" what="view evaluation results" />
  )
}
