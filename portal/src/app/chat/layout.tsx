"use client"

import { PendingInvitations } from "@/components/auth/PendingInvitations"
import { ProtectedRoute } from "@/components/auth/ProtectedRoute"

export default function ChatLayout({ children }: { children: React.ReactNode }) {
  return (
    <ProtectedRoute>
      <div className="flex h-screen flex-col bg-background">
        <div className="px-4 pt-2 empty:hidden">
          <PendingInvitations />
        </div>
        {children}
      </div>
    </ProtectedRoute>
  )
}
