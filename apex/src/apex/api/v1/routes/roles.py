"""Roles and role-assignment endpoints (enterprise, admin-only)."""

from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import require_enterprise, require_feature, require_permission
from apex.core.database import get_db
from apex.models.role import Role, RoleAssignment
from apex.models.user import OrganizationMember
from apex.repositories.role_repository import RoleRepository

router = APIRouter(
    prefix="/roles",
    tags=["roles"],
    dependencies=[Depends(require_feature("custom_roles")), Depends(require_enterprise)],
)


# ── Pydantic schemas ──────────────────────────────────────────────────────────

class RoleCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    permissions: List[str] = Field(..., min_length=1)


class RoleUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    permissions: Optional[List[str]] = None


class RoleResponse(BaseModel):
    id: UUID
    organization_id: UUID
    name: str
    permissions: List[str]
    is_system: bool
    created_at: str

    @classmethod
    def from_role(cls, role: Role) -> "RoleResponse":
        return cls(
            id=role.id,
            organization_id=role.organization_id,
            name=role.name,
            permissions=role.permissions,
            is_system=role.is_system,
            created_at=role.created_at.isoformat(),
        )


class AssignRoleRequest(BaseModel):
    role_id: UUID


# ── Helpers ───────────────────────────────────────────────────────────────────

def _org_id(principal: dict) -> UUID:
    return UUID(principal["org_id"])


# ── Role CRUD ─────────────────────────────────────────────────────────────────

@router.get("", response_model=List[RoleResponse])
async def list_roles(
    principal: dict = Depends(require_permission("org:manage")),
    db: AsyncSession = Depends(get_db),
):
    repo = RoleRepository(db)
    roles = await repo.list_by_org(_org_id(principal))
    return [RoleResponse.from_role(r) for r in roles]


@router.post("", response_model=RoleResponse, status_code=status.HTTP_201_CREATED)
async def create_role(
    body: RoleCreate,
    principal: dict = Depends(require_permission("org:manage")),
    db: AsyncSession = Depends(get_db),
):
    org_id = _org_id(principal)
    repo = RoleRepository(db)
    existing = await repo.get_by_name(org_id, body.name)
    if existing:
        raise HTTPException(status_code=400, detail=f"Role '{body.name}' already exists")
    role = await repo.create(
        organization_id=org_id,
        name=body.name,
        permissions=body.permissions,
        is_system=False,
    )
    await db.commit()
    await db.refresh(role)
    return RoleResponse.from_role(role)


@router.patch("/{role_id}", response_model=RoleResponse)
async def update_role(
    role_id: UUID,
    body: RoleUpdate,
    principal: dict = Depends(require_permission("org:manage")),
    db: AsyncSession = Depends(get_db),
):
    repo = RoleRepository(db)
    role = await repo.get(role_id)
    if role is None or role.organization_id != _org_id(principal):
        raise HTTPException(status_code=404, detail="Role not found")
    if role.is_system:
        raise HTTPException(status_code=403, detail="System roles cannot be modified")
    updates = body.model_dump(exclude_none=True)
    if updates:
        updated = await repo.update(role_id, **updates)
        if updated is None:
            raise HTTPException(status_code=404, detail="Role not found")
        role = updated
    await db.commit()
    await db.refresh(role)
    return RoleResponse.from_role(role)


@router.delete("/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_role(
    role_id: UUID,
    principal: dict = Depends(require_permission("org:manage")),
    db: AsyncSession = Depends(get_db),
):
    repo = RoleRepository(db)
    role = await repo.get(role_id)
    if role is None or role.organization_id != _org_id(principal):
        raise HTTPException(status_code=404, detail="Role not found")
    if role.is_system:
        raise HTTPException(status_code=403, detail="System roles cannot be deleted")

    # Block deletion if still assigned to any member
    result = await db.execute(
        select(RoleAssignment.id).where(RoleAssignment.role_id == role_id).limit(1)
    )
    if result.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Role is still assigned to one or more members")

    await repo.delete(role_id)
    await db.commit()


# ── Member assignment ─────────────────────────────────────────────────────────

@router.post("/members/{user_id}/roles", response_model=dict, status_code=status.HTTP_201_CREATED)
async def assign_role(
    user_id: UUID,
    body: AssignRoleRequest,
    principal: dict = Depends(require_permission("org:members")),
    db: AsyncSession = Depends(get_db),
):
    org_id = _org_id(principal)

    # Verify the target is an active member of this org
    result = await db.execute(
        select(OrganizationMember).where(
            OrganizationMember.user_id == user_id,
            OrganizationMember.organization_id == org_id,
            OrganizationMember.is_active.is_(True),
        )
    )
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Member not found in this organization")

    repo = RoleRepository(db)
    role = await repo.get(body.role_id)
    if role is None or role.organization_id != org_id:
        raise HTTPException(status_code=404, detail="Role not found")

    await repo.assign(user_id, body.role_id, org_id)
    await db.commit()
    return {"assigned": True}


@router.delete("/members/{user_id}/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unassign_role(
    user_id: UUID,
    role_id: UUID,
    principal: dict = Depends(require_permission("org:members")),
    db: AsyncSession = Depends(get_db),
):
    org_id = _org_id(principal)
    repo = RoleRepository(db)
    removed = await repo.unassign(user_id, role_id, org_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Assignment not found")
    await db.commit()


@router.get("/members/{user_id}/roles", response_model=List[RoleResponse])
async def list_member_roles(
    user_id: UUID,
    principal: dict = Depends(require_permission("org:members")),
    db: AsyncSession = Depends(get_db),
):
    org_id = _org_id(principal)
    repo = RoleRepository(db)
    assignments = await repo.assignments_for_user(user_id, org_id)
    roles = []
    for a in assignments:
        role = await repo.get(a.role_id)
        if role:
            roles.append(RoleResponse.from_role(role))
    return roles
