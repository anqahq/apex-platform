"""Login upgrades a legacy bcrypt password hash to argon2."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import bcrypt
import pytest

from apex.core.exceptions import AuthenticationError
from apex.core.security import verify_password
from apex.services.auth_service import AuthService


async def _login(user, password):
    org = SimpleNamespace(id=uuid4(), name="o", slug="o")
    member = SimpleNamespace(role="org_admin")
    session = MagicMock()
    session.commit = AsyncMock()
    memberships = MagicMock()
    memberships.first_active = AsyncMock(return_value=None)
    memberships.list_active = AsyncMock(return_value=[(member, org)])
    users = MagicMock()
    users.get_by_email = AsyncMock(return_value=user)
    role_service = MagicMock()
    role_service.resolve_permissions = AsyncMock(return_value=[])
    tokens = MagicMock()
    tokens.issue = AsyncMock(return_value="r")
    throttle = MagicMock()
    throttle.check = AsyncMock()
    throttle.clear = AsyncMock()
    throttle.record_failure = AsyncMock()
    service = AuthService(
        session=session,
        users=users,
        memberships=memberships,
        sso_configs=MagicMock(forced_org_ids=AsyncMock(return_value=set())),
        role_repo=MagicMock(),
        role_service=role_service,
        refresh_tokens=tokens,
        throttle=throttle,
        allow_signup=True,
    )
    return await service.login("a@b.c", password), session, throttle


@pytest.mark.asyncio
async def test_login_with_bcrypt_hash_stores_argon2():
    old = bcrypt.hashpw(b"secret", bcrypt.gensalt()).decode()
    user = SimpleNamespace(
        id=uuid4(), email="a@b.c", name="n", is_super_admin=False, is_active=True, password_hash=old
    )
    result, session, throttle = await _login(user, "secret")
    assert result.refresh_token == "r"
    assert user.password_hash.startswith("$argon2")
    assert verify_password("secret", user.password_hash)
    session.commit.assert_awaited()
    throttle.clear.assert_awaited()


@pytest.mark.asyncio
async def test_failed_login_keeps_hash_and_records_attempt():
    old = bcrypt.hashpw(b"secret", bcrypt.gensalt()).decode()
    user = SimpleNamespace(id=uuid4(), is_active=True, password_hash=old)
    with pytest.raises(AuthenticationError, match="Incorrect email or password"):
        await _login(user, "wrong")
    assert user.password_hash == old
