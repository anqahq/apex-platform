import type { ReactNode } from "react"
import { RequireFeature } from "@/components/features/FeatureGate"

export default function Layout({ children }: { children: ReactNode }) {
  return <RequireFeature feature="custom_roles">{children}</RequireFeature>
}
