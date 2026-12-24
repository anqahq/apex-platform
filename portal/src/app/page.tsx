"use client"

import { useEffect } from "react"
import { useRouter } from "next/navigation"
import { Loader2 } from "lucide-react"
import { useAuthStore } from "@/lib/store/authStore"
import { useAuthHydrated } from "@/lib/hooks/useAuthHydrated"
import { postAuthPathForRole } from "@/lib/auth/roles"

export default function Home() {
  const router = useRouter()
  const hydrated = useAuthHydrated()
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated)
  const user = useAuthStore((s) => s.user)

  useEffect(() => {
    if (!hydrated) return
    if (!isAuthenticated || !user) {
      router.replace("/login")
      return
    }
    router.replace(postAuthPathForRole(user.currentRole))
  }, [hydrated, isAuthenticated, user, router])

  return (
    <div className="flex min-h-screen items-center justify-center bg-background">
      <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
    </div>
  )
}
