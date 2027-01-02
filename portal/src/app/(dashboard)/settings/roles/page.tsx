"use client"

import { useState } from "react"
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query"
import { Shield, Plus, Trash2, Pencil, Check, X } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Badge } from "@/components/ui/badge"
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog"
import { PermissionGate } from "@/components/auth/PermissionGate"
import { NeedsPermission } from "@/components/auth/NeedsPermission"
import { rolesApi, ALL_PERMISSIONS, type Role } from "@/lib/api/roles"

export default function RolesPage() {
  return (
    <PermissionGate
      permission="org:manage"
      fallback={<NeedsPermission permission="org:manage" what="manage roles" />}
    >
      <RolesManager />
    </PermissionGate>
  )
}

function RolesManager() {
  const qc = useQueryClient()
  const [creating, setCreating] = useState(false)
  const [editing, setEditing] = useState<Role | null>(null)
  const [form, setForm] = useState({ name: "", permissions: [] as string[] })

  const { data: roles = [], isLoading } = useQuery({
    queryKey: ["roles"],
    queryFn: rolesApi.list,
  })

  const createMutation = useMutation({
    mutationFn: rolesApi.create,
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["roles"] }); setCreating(false) },
  })

  const updateMutation = useMutation({
    mutationFn: ({ id, data }: { id: string; data: { name?: string; permissions?: string[] } }) =>
      rolesApi.update(id, data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["roles"] }); setEditing(null) },
  })

  const deleteMutation = useMutation({
    mutationFn: rolesApi.delete,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["roles"] }),
  })

  function openCreate() {
    setForm({ name: "", permissions: [] })
    setCreating(true)
  }

  function openEdit(role: Role) {
    setForm({ name: role.name, permissions: [...role.permissions] })
    setEditing(role)
  }

  function togglePerm(perm: string) {
    setForm(f => ({
      ...f,
      permissions: f.permissions.includes(perm)
        ? f.permissions.filter(p => p !== perm)
        : [...f.permissions, perm],
    }))
  }

  function submitCreate() {
    if (!form.name || form.permissions.length === 0) return
    createMutation.mutate({ name: form.name, permissions: form.permissions })
  }

  function submitEdit() {
    if (!editing) return
    updateMutation.mutate({ id: editing.id, data: { name: form.name, permissions: form.permissions } })
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <Shield className="h-6 w-6 text-primary" />
          <div>
            <h1 className="text-3xl font-bold">Roles</h1>
            <p className="text-muted-foreground">Manage custom roles and their permissions</p>
          </div>
        </div>
        <Button onClick={openCreate}>
          <Plus className="h-4 w-4 mr-2" />
          New Role
        </Button>
      </div>

      {isLoading ? (
        <p className="text-muted-foreground text-sm">Loading roles…</p>
      ) : (
        <div className="space-y-3">
          {roles.map(role => (
            <Card key={role.id}>
              <CardContent className="flex items-start justify-between pt-4">
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <span className="font-medium">{role.name}</span>
                    {role.is_system && (
                      <Badge variant="secondary" className="text-xs">system</Badge>
                    )}
                  </div>
                  <div className="flex flex-wrap gap-1 mt-1">
                    {role.permissions.map(p => (
                      <Badge key={p} variant="outline" className="text-xs font-mono">{p}</Badge>
                    ))}
                  </div>
                </div>
                {!role.is_system && (
                  <div className="flex gap-2 shrink-0 ml-4">
                    <Button variant="ghost" size="icon" onClick={() => openEdit(role)}>
                      <Pencil className="h-4 w-4" />
                    </Button>
                    <Button
                      variant="ghost"
                      size="icon"
                      className="text-destructive"
                      onClick={() => deleteMutation.mutate(role.id)}
                      disabled={deleteMutation.isPending}
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </div>
                )}
              </CardContent>
            </Card>
          ))}
          {roles.length === 0 && (
            <p className="text-muted-foreground text-sm">No roles yet. Create one above.</p>
          )}
        </div>
      )}

      {/* Create / Edit dialog */}
      <Dialog open={creating || !!editing} onOpenChange={open => { if (!open) { setCreating(false); setEditing(null) } }}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>{creating ? "New Role" : `Edit ${editing?.name}`}</DialogTitle>
          </DialogHeader>

          <div className="space-y-4 py-2">
            <div>
              <label className="text-sm font-medium mb-1 block">Name</label>
              <Input
                value={form.name}
                onChange={e => setForm(f => ({ ...f, name: e.target.value }))}
                placeholder="e.g. content-reviewer"
                disabled={!!editing && editing.is_system}
              />
            </div>

            <div>
              <label className="text-sm font-medium mb-2 block">Permissions</label>
              <div className="flex flex-wrap gap-2 max-h-48 overflow-y-auto">
                {ALL_PERMISSIONS.map(perm => {
                  const active = form.permissions.includes(perm)
                  return (
                    <button
                      key={perm}
                      type="button"
                      onClick={() => togglePerm(perm)}
                      className={`inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs font-mono border transition-colors ${
                        active
                          ? "bg-primary text-primary-foreground border-primary"
                          : "border-border hover:bg-muted"
                      }`}
                    >
                      {active && <Check className="h-3 w-3" />}
                      {perm}
                    </button>
                  )
                })}
              </div>
            </div>
          </div>

          <DialogFooter>
            <Button variant="outline" onClick={() => { setCreating(false); setEditing(null) }}>
              Cancel
            </Button>
            <Button
              onClick={creating ? submitCreate : submitEdit}
              disabled={createMutation.isPending || updateMutation.isPending}
            >
              {creating ? "Create" : "Save"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
