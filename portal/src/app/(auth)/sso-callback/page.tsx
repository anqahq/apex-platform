"use client"

import { useEffect, useState } from "react"
import { useRouter } from "next/navigation"
import { mapAuthUserFromApi } from "@/lib/auth/mapApiUser"
import { useAuthStore } from "@/lib/store/authStore"
import { authApi } from "@/lib/api/auth"
import { postAuthPathForRole } from "@/lib/auth/roles"
import { Loader2 } from "lucide-react"

export default function SsoCallbackPage() {
  const router = useRouter()
  const { setAuth } = useAuthStore()
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const hash = window.location.hash.slice(1) // strip leading #
    const params = new URLSearchParams(hash)
    const accessToken = params.get("sso_access_token")
    const refreshToken = params.get("sso_refresh_token")

    if (!accessToken) {
      setError("SSO login failed: no access token received.")
      return
    }

    // Store tokens and fetch user profile.
    localStorage.setItem("apex_token", accessToken)
    if (refreshToken) {
      localStorage.setItem("apex_refresh_token", refreshToken)
    }

    authApi
      .getCurrentUser()
      .then((user) => {
        setAuth(user, accessToken)
        router.replace(postAuthPathForRole(user.currentRole))
      })
      .catch(() => {
        setError("SSO login failed: could not load user profile. Please try again.")
      })
  }, [router, setAuth])

  if (error) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <div className="max-w-md text-center space-y-4">
          <p className="text-destructive font-medium">{error}</p>
          <a href="/login" className="text-primary underline text-sm">
            Back to login
          </a>
        </div>
      </div>
    )
  }

  return (
    <div className="flex min-h-screen items-center justify-center">
      <div className="flex flex-col items-center gap-3 text-muted-foreground">
        <Loader2 className="h-8 w-8 animate-spin" />
        <p className="text-sm">Completing SSO login…</p>
      </div>
    </div>
  )
}
