"use client"

import { notFound } from "next/navigation"
import type { ReactNode } from "react"
import type { FeatureName } from "@/lib/api/meta"
import { useFeatures } from "@/lib/hooks/useFeatures"

/** Renders children only when the feature is enabled; nothing otherwise. */
export function FeatureGate({ feature, children }: { feature: FeatureName; children: ReactNode }) {
  const { isEnabled } = useFeatures()
  return isEnabled(feature) ? <>{children}</> : null
}

/** Page-level gate: renders the not-found page when the feature is disabled. */
export function RequireFeature({ feature, children }: { feature: FeatureName; children: ReactNode }) {
  const { isEnabled, isLoading } = useFeatures()
  if (isLoading) return null
  if (!isEnabled(feature)) notFound()
  return <>{children}</>
}
