"""Unit tests for RoleService.resolve_permissions."""

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from apex.services.role_service import RoleService


def _role(permissions: list[str]) -> MagicMock:
    r = MagicMock()
    r.permissions = permissions
    return r


def _assignment(role_id) -> MagicMock:
    a = MagicMock()
    a.role_id = role_id
    return a


def _make_service(*, assignments, roles_by_id):
    """Build a RoleService with mocked repo and session."""
    session = AsyncMock()
    service = RoleService(session)
    service.repo = AsyncMock()
    service.repo.assignments_for_user = AsyncMock(return_value=assignments)
    service.repo.get = AsyncMock(side_effect=lambda rid: roles_by_id.get(rid))
    return service


# ── Union of multiple roles ────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_resolve_unions_multiple_roles():
    r1_id, r2_id = uuid4(), uuid4()
    service = _make_service(
        assignments=[_assignment(r1_id), _assignment(r2_id)],
        roles_by_id={
            r1_id: _role(["agents:view"]),
            r2_id: _role(["knowledge:view"]),
        },
    )
    perms = await service.resolve_permissions(uuid4(), uuid4())
    assert "agents:view" in perms
    assert "knowledge:view" in perms


@pytest.mark.asyncio
async def test_resolve_deduplicates_permissions():
    r1_id, r2_id = uuid4(), uuid4()
    service = _make_service(
        assignments=[_assignment(r1_id), _assignment(r2_id)],
        roles_by_id={
            r1_id: _role(["agents:view"]),
            r2_id: _role(["agents:view", "knowledge:view"]),
        },
    )
    perms = await service.resolve_permissions(uuid4(), uuid4())
    assert perms.count("agents:view") == 1


# ── Wildcard expansion ────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_resolve_expands_resource_wildcard():
    r_id = uuid4()
    service = _make_service(
        assignments=[_assignment(r_id)],
        roles_by_id={r_id: _role(["agents:*"])},
    )
    perms = await service.resolve_permissions(uuid4(), uuid4())
    assert "agents:create" in perms
    assert "agents:edit" in perms
    assert "agents:view" in perms
    assert "agents:delete" in perms


@pytest.mark.asyncio
async def test_resolve_global_wildcard_returns_star():
    r_id = uuid4()
    service = _make_service(
        assignments=[_assignment(r_id)],
        roles_by_id={r_id: _role(["*"])},
    )
    perms = await service.resolve_permissions(uuid4(), uuid4())
    assert perms == ["*"]


# ── Legacy fallback ───────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_resolve_falls_back_to_role_permissions_when_no_assignments():
    session = AsyncMock()

    # Simulate no assignments but a member with role=org_admin
    member = MagicMock()
    member.role = "org_admin"
    session.execute = AsyncMock(return_value=AsyncMock(scalar_one_or_none=MagicMock(return_value=member)))

    service = RoleService(session)
    service.repo = AsyncMock()
    service.repo.assignments_for_user = AsyncMock(return_value=[])

    perms = await service.resolve_permissions(uuid4(), uuid4())
    # org_admin has org:manage etc in ROLE_PERMISSIONS
    assert any("agents" in p for p in perms)


@pytest.mark.asyncio
async def test_resolve_returns_empty_when_no_assignments_and_no_member():
    session = AsyncMock()
    session.execute = AsyncMock(return_value=AsyncMock(scalar_one_or_none=MagicMock(return_value=None)))

    service = RoleService(session)
    service.repo = AsyncMock()
    service.repo.assignments_for_user = AsyncMock(return_value=[])

    perms = await service.resolve_permissions(uuid4(), uuid4())
    assert perms == []
