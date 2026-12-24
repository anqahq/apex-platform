import { Suspense } from "react"
import { Loader2 } from "lucide-react"
import { AcceptInviteClient } from "./AcceptInviteClient"

function AcceptInviteFallback() {
  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" aria-hidden />
    </div>
  )
}

export default function AcceptInvitePage() {
  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <Suspense fallback={<AcceptInviteFallback />}>
        <AcceptInviteClient />
      </Suspense>
    </div>
  )
}
