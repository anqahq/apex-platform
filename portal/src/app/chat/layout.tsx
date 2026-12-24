"use client"

import { ProtectedRoute } from "@/components/auth/ProtectedRoute"

export default function ChatLayout({ children }: { children: React.ReactNode }) {
  return (
    <ProtectedRoute>
      <div className="flex h-screen flex-col bg-background">
        {children}
      </div>
    </ProtectedRoute>
  )
}
