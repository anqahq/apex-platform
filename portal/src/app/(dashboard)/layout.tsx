"use client"

import { useRouter } from "next/navigation"
import { useEffect } from "react"
import { Loader2 } from "lucide-react"
import { Sidebar } from "@/components/layout/Sidebar"
import { Header } from "@/components/layout/Header"
import { PendingInvitations } from "@/components/auth/PendingInvitations"
import { ProtectedRoute } from "@/components/auth/ProtectedRoute"
import { useAuthStore } from "@/lib/store/authStore"
import { useAuthHydrated } from "@/lib/hooks/useAuthHydrated"
import { isEndUserRole } from "@/lib/auth/roles"

export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode
}) {
  const router = useRouter()
  const user = useAuthStore((s) => s.user)
  const hydrated = useAuthHydrated()

  useEffect(() => {
    if (!hydrated || !user) return
    if (isEndUserRole(user.currentRole)) {
      router.replace("/chat")
    }
  }, [hydrated, user, router])

  const blockDashboardChrome =
    !hydrated || (user != null && isEndUserRole(user.currentRole))

  return (
    <ProtectedRoute>
      {blockDashboardChrome ? (
        <div className="flex h-screen items-center justify-center bg-background">
          <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
        </div>
      ) : (
        <div className="flex h-screen overflow-hidden">
          <Sidebar />
          <div className="flex flex-1 flex-col overflow-hidden">
            <Header />
            <main className="flex-1 space-y-4 overflow-y-auto bg-muted/50 p-6">
              <PendingInvitations />
              {children}
            </main>
          </div>
        </div>
      )}
    </ProtectedRoute>
  )
}
