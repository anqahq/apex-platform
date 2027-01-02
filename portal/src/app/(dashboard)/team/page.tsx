"use client"

import { useState } from "react"
import { useMutation } from "@tanstack/react-query"
import { authApi } from "@/lib/api/auth"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { ProtectedRoute } from "@/components/auth/ProtectedRoute"
import { Loader2, Copy, Check, UserPlus } from "lucide-react"

function isInviteWithToken(
  r: Awaited<ReturnType<typeof authApi.invite>>
): r is { invite_token: string; email: string } {
  return "invite_token" in r && typeof (r as { invite_token?: string }).invite_token === "string"
}

export default function TeamPage() {
  const [email, setEmail] = useState("")
  const [name, setName] = useState("")
  const [error, setError] = useState("")
  const [result, setResult] = useState<Awaited<ReturnType<typeof authApi.invite>> | null>(null)
  const [copied, setCopied] = useState(false)

  const inviteMutation = useMutation({
    mutationFn: () =>
      authApi.invite({
        email: email.trim(),
        name: name.trim() || undefined,
      }),
    onSuccess: (data) => {
      setError("")
      setResult(data)
      setCopied(false)
    },
    onError: (err: unknown) => {
      const detail =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        "Could not send invite. Try again."
      setError(typeof detail === "string" ? detail : "Could not send invite. Try again.")
    },
  })

  const inviteLink =
    typeof window !== "undefined" && result && isInviteWithToken(result)
      ? `${window.location.origin}/accept-invite?token=${encodeURIComponent(result.invite_token)}`
      : ""

  const handleCopy = async () => {
    if (!inviteLink) return
    try {
      await navigator.clipboard.writeText(inviteLink)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      setCopied(false)
    }
  }

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    setResult(null)
    if (!email.trim()) {
      setError("Email is required")
      return
    }
    inviteMutation.mutate()
  }

  const resetForm = () => {
    setResult(null)
    setEmail("")
    setName("")
    setError("")
  }

  return (
    <ProtectedRoute requiredPermission="org:members">
      <div className="mx-auto max-w-lg space-y-6">
        <div>
          <h1 className="text-3xl font-bold">Team</h1>
          <p className="text-muted-foreground">
            Invite people as chat-only users. They sign up via your link and land on chat.
          </p>
        </div>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-lg">
              <UserPlus className="h-5 w-5" />
              Invite by email
            </CardTitle>
            <CardDescription>
              New addresses get an invite link to hand over. Existing accounts get an invitation they must
              accept before they join this organization as team members with chat access.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {result ? (
              <div className="space-y-4">
                {isInviteWithToken(result) ? (
                  <>
                    <p className="text-sm text-muted-foreground">
                      Share this link with <span className="font-medium text-foreground">{result.email}</span>.
                      They will choose a password and then open chat.
                    </p>
                    <div className="flex gap-2">
                      <Input readOnly value={inviteLink} className="font-mono text-xs" />
                      <Button type="button" variant="outline" size="icon" onClick={() => void handleCopy()}>
                        {copied ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
                      </Button>
                    </div>
                    {copied ? <p className="text-xs text-green-600">Copied to clipboard</p> : null}
                  </>
                ) : (
                  <p className="text-sm text-muted-foreground">
                    <span className="font-medium text-foreground">{result.email}</span> already has an account
                    and was added to your organization. They can sign in with their existing password. If they
                    belong to multiple organizations, they may need to switch organization after login.
                  </p>
                )}
                <Button type="button" variant="secondary" onClick={resetForm}>
                  Invite someone else
                </Button>
              </div>
            ) : (
              <form onSubmit={handleSubmit} className="space-y-4">
                {error ? (
                  <div className="rounded-md bg-destructive/15 p-3 text-sm text-destructive">{error}</div>
                ) : null}
                <div className="space-y-2">
                  <Label htmlFor="invite-email">Email</Label>
                  <Input
                    id="invite-email"
                    type="email"
                    autoComplete="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="colleague@company.com"
                    required
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="invite-name">Name (optional)</Label>
                  <Input
                    id="invite-name"
                    type="text"
                    autoComplete="name"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="Jane Doe"
                  />
                </div>
                <Button type="submit" disabled={inviteMutation.isPending}>
                  {inviteMutation.isPending ? (
                    <>
                      <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                      Sending…
                    </>
                  ) : (
                    "Create invite"
                  )}
                </Button>
              </form>
            )}
          </CardContent>
        </Card>
      </div>
    </ProtectedRoute>
  )
}
