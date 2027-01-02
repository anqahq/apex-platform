export function NeedsPermission({ permission, what }: { permission: string; what: string }) {
  return (
    <p className="text-sm text-muted-foreground" role="note">
      You need the <code>{permission}</code> permission to {what}.
    </p>
  )
}
