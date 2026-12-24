# Phase 3.3 — Implementation Plan (Advanced RBAC)

**Spec:** `docs/planning/phases/PHASE_3_ENTERPRISE.md §3.3`
**Status:** Not started
**Prerequisite reading:** `docs/PROJECT_STATE.md`, `CLAUDE.md`, and — critically — the
**existing permission scaffolding**: `apex/src/apex/core/security.py`
(`ROLE_PERMISSIONS`, `expand_permissions`, `get_role_permissions`, `has_permission`,
`TokenData.permissions`) and `apex/src/apex/api/dependencies.py` (`require_scope`,
`get_current_principal`, `_scope_to_permission`).

> **Build on what exists — do not reinvent.** Apex already has permission strings
> (`{resource}:{action}`), wildcard expansion (`agents:*`, `*`), `has_permission`, and a
> `require_scope("...")` dependency that checks both JWT permissions and API-key scopes.
> Today those permissions come from a **static** `ROLE_PERMISSIONS` map keyed by the
> built-in role on `OrganizationMember.role`. **3.3 makes roles data-driven**: custom
> `Role` rows with their own permission lists, assignable per member, resolved into the
> same JWT `permissions` claim the existing `has_permission`/`require_scope` already
> consume. The enforcement layer barely changes; the *source* of permissions does.

---

## What changes vs. what stays

| Layer | Today | After 3.3 |
|-------|-------|-----------|
| Permission strings | `agents:write`, `evaluation:read`, ... | unchanged |
| `has_permission` / `expand_permissions` | in `security.py` | unchanged |
| `require_scope("agents:write")` | dependency exists | **rename/alias to `require_permission`**, same logic |
| Where permissions come from | static `ROLE_PERMISSIONS[member.role]` | union of assigned `Role.permissions` (DB), falling back to built-ins |
| JWT `permissions` claim | baked at login from static map | baked from resolved role assignments |

**Built-in roles to seed** (as `Role` rows, `is_system=True`, on org creation):
- `admin` — `["*"]`
- `agent_builder` — `agents:*`, `knowledge:*`, `tools:*` (no `org:*`, no `billing:*`)
- `analyst` — `evaluation:read`, `monitoring:read`, `conversations:read`
- `end_user` — chat only (already the implicit baseline)

---

## Dependency order

```
A. Role + RoleAssignment models + migration         (no deps)
B. RoleRepository                                    (needs A)
C. Permission resolution: assignments → permissions  (needs B, reuses expand_permissions)
D. Seed built-in roles on org creation               (needs B)
E. require_permission dependency (alias require_scope)(needs C)
F. Bake resolved permissions into JWT at login/switch (needs C)
G. Roles + assignment API endpoints                  (needs B)
H. Replace remaining hardcoded role checks           (needs E)
I. Portal roles management page                       (needs G)
J. Tests                                             (alongside)
```

---

## A — `Role` + `RoleAssignment` models

**File:** `apex/src/apex/models/role.py` *(new)*

```python
class Role(BaseModel):
    __tablename__ = "roles"
    organization_id: Mapped[UUID]      # FK orgs ON DELETE CASCADE, indexed
    name: Mapped[str]                  # unique per org
    permissions: Mapped[list[str]]     # JSONB — ["agents:write", "evaluation:read", ...]
    is_system: Mapped[bool]            # built-in (seeded), not deletable/editable
    # unique (organization_id, name)

class RoleAssignment(BaseModel):
    __tablename__ = "role_assignments"
    organization_id: Mapped[UUID]      # FK orgs ON DELETE CASCADE
    user_id: Mapped[UUID]              # FK users ON DELETE CASCADE
    role_id: Mapped[UUID]              # FK roles ON DELETE CASCADE
    # unique (user_id, role_id, organization_id)
```

- A member may hold **multiple** roles in an org → permissions are the union.
- `OrganizationMember.role` (the legacy string column) stays for backward compat and as
  the default seed; new assignments live in `RoleAssignment`. During migration, backfill
  one `RoleAssignment` per existing member pointing at the matching seeded built-in role.

**Checklist:**
- [ ] `models/role.py`; import in `models/__init__.py`.
- [ ] Migration; unique constraints; backfill assignments from existing `member.role`.

---

## B — `RoleRepository`

**File:** `apex/src/apex/repositories/role_repository.py` *(new)*

```python
class RoleRepository(BaseRepository[Role]):
    async def list_by_org(self, org_id) -> list[Role]
    async def get(self, role_id) -> Role | None
    async def create / update / delete(...)                 # delete blocked if is_system
    async def assignments_for_user(self, user_id, org_id) -> list[RoleAssignment]
    async def assign(self, user_id, role_id, org_id) -> RoleAssignment
    async def unassign(self, user_id, role_id, org_id) -> bool
    async def seed_builtins(self, org_id) -> None            # idempotent
```

**Checklist:**
- [ ] Repo: role CRUD (system-role guard) + assign/unassign + `seed_builtins`.

---

## C — Permission resolution

**File:** `apex/src/apex/services/role_service.py` *(new)*

```python
async def resolve_permissions(self, user_id, org_id) -> list[str]:
    assignments = await self.repo.assignments_for_user(user_id, org_id)
    perms: set[str] = set()
    for a in assignments:
        perms.update((await self.repo.get(a.role_id)).permissions)
    if not assignments:                       # legacy fallback
        perms.update(ROLE_PERMISSIONS.get(member.role, []))
    return expand_permissions(list(perms))    # reuse security.py
```

Reuse `expand_permissions` — wildcard semantics stay identical to today.

**Checklist:**
- [ ] `resolve_permissions` (union of role perms, legacy fallback, `expand_permissions`).

---

## D — Seed built-ins on org creation

Call `role_repo.seed_builtins(org_id)` wherever an org is created (registration +
`switch-org`/create-org path in `auth.py`). Idempotent so re-runs are safe.

**Checklist:**
- [ ] Seed `admin`/`agent_builder`/`analyst`/`end_user` on org creation.

---

## E — `require_permission` dependency

`require_scope` in `dependencies.py` already does exactly this check. Add a clearer
alias `require_permission(perm)` (or rename + keep `require_scope` as alias for API-key
callers). No new logic — it reads `principal["permissions"]` and calls `has_permission`.

**Checklist:**
- [ ] `require_permission("agents:write")` dependency (thin alias over existing logic).

---

## F — Bake resolved permissions into the JWT

In `auth.py` login / refresh / switch-org, replace the static
`get_role_permissions(role)` call with `await role_service.resolve_permissions(user_id,
org_id)` when building `TokenData.permissions`. Everything downstream
(`has_permission`, `require_scope`/`require_permission`) keeps working unchanged because
the *claim shape* is identical.

> **Token freshness:** permissions are snapshotted into the JWT at login. A role change
> takes effect on next token refresh. Document this; if instant revocation is needed,
> that's a separate (out-of-scope) concern — note it, don't build it now.

**Checklist:**
- [ ] `TokenData.permissions` sourced from `resolve_permissions` at login/refresh/switch.

---

## G — Roles + assignment API

**File:** `apex/src/apex/api/v1/routes/roles.py` *(new)* — `require_enterprise` + admin.

```
GET    /roles                       list org roles
POST   /roles                       create custom role
PATCH  /roles/{id}                  edit (403 if is_system)
DELETE /roles/{id}                  delete (403 if is_system or still assigned)
POST   /members/{user_id}/roles     assign {role_id}
DELETE /members/{user_id}/roles/{role_id}   unassign
```

**Checklist:**
- [ ] Role CRUD + member assignment endpoints; system-role protection.

---

## H — Replace hardcoded role checks

Grep routes for direct `member.role == "..."` / `org_role ==` checks and replace with
`Depends(require_permission("..."))`. This is the payoff: enforcement becomes uniform
and custom roles actually grant access.

**Checklist:**
- [ ] No route makes a literal role-string comparison; all use permission checks.

---

## I — Portal roles management

**Files:** `portal/src/app/(dashboard)/settings/roles/page.tsx` *(new)*,
`portal/src/lib/api/roles.ts` *(new)*.

- List roles (system badge on built-ins); create/edit custom roles with a
  permission-string picker grouped by resource.
- Members tab: show each member's assigned roles; assign/unassign.

**Checklist:**
- [ ] Roles page (create custom role, permission picker) + member assignment UI.

---

## J — Tests

- **Unit** `tests/unit/services/test_role_service.py`: union of multiple roles; wildcard
  expansion; legacy fallback when no assignments.
- **Unit** `tests/unit/api/test_require_permission.py`: allow/deny per permission;
  API-key scope path still honoured.
- **Integration** `tests/integration/api/test_roles.py`: seed-on-create; custom role
  grants access to a previously-forbidden route after re-login; system role can't be
  deleted; org isolation.

---

## Completion criteria

- [ ] Built-in roles seeded on org creation; existing members backfilled.
- [ ] Custom roles can be created and assigned; permissions resolve as the union and
      flow into the JWT, enforced by the **existing** `has_permission` machinery.
- [ ] No route compares role strings directly anymore.
- [ ] System roles are non-deletable/non-editable.
- [ ] `docs/PROJECT_STATE.md` Phase 3.3 → ✅; `docs/DECISIONS.md` entry (data-driven roles
      layered on existing permission strings; multi-role union; JWT snapshot freshness tradeoff).

---

## Files touched — quick reference

| File | Action |
|------|--------|
| `apex/src/apex/models/role.py` | New — `Role`, `RoleAssignment` |
| `apex/src/apex/models/__init__.py` | Import |
| `apex/src/apex/repositories/role_repository.py` | New |
| `apex/src/apex/services/role_service.py` | New — `resolve_permissions`, `seed_builtins` |
| `apex/src/apex/api/dependencies.py` | Add `require_permission` (alias `require_scope`) |
| `apex/src/apex/api/v1/routes/roles.py` | New — role + assignment endpoints |
| `apex/src/apex/api/v1/routes/auth.py` | Resolve perms into JWT; seed on org create |
| `apex/src/apex/api/v1/routes/*.py` | Replace hardcoded role checks |
| `portal/src/app/(dashboard)/settings/roles/page.tsx` | New |
| `portal/src/lib/api/roles.ts` | New |
| `docs/PROJECT_STATE.md`, `docs/DECISIONS.md` | Status + decision |
| `alembic/versions/` | Migration (roles, role_assignments) + member backfill |
