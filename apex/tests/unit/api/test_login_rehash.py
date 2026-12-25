"""Login upgrades a legacy bcrypt password hash to argon2."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import bcrypt
import pytest

from apex.api.v1.routes import auth
from apex.api.v1.schemas.auth import LoginRequest
from apex.core.security import verify_password


def _result(**kw):
    r = MagicMock()
    for k, v in kw.items():
        getattr(r, k).return_value = v
    return r


async def _login(user, password):
    db = MagicMock()
    org = SimpleNamespace(id=uuid4(), name="o", slug="o")
    member = SimpleNamespace(role="org_admin")
    db.execute = AsyncMock(
        side_effect=[
            _result(scalar_one_or_none=user),
            _result(first=None),
            _result(all=[(member, org)]),
        ]
    )
    db.commit = AsyncMock()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    with patch.object(auth, "_check_brute_force", AsyncMock()), patch.object(
        auth, "_clear_brute_force", AsyncMock()
    ), patch.object(auth, "_record_failed_attempt", AsyncMock()), patch.object(
        auth, "_store_refresh_token", AsyncMock(return_value="r")
    ), patch.object(auth, "_build_token_response", AsyncMock(return_value="ok")):
        return await auth.login(request, LoginRequest(email="a@b.c", password=password), db), db


@pytest.mark.asyncio
async def test_login_with_bcrypt_hash_stores_argon2():
    old = bcrypt.hashpw(b"secret", bcrypt.gensalt()).decode()
    user = SimpleNamespace(id=uuid4(), is_active=True, password_hash=old)
    resp, db = await _login(user, "secret")
    assert resp == "ok"
    assert user.password_hash.startswith("$argon2")
    assert verify_password("secret", user.password_hash)
    db.commit.assert_awaited()


@pytest.mark.asyncio
async def test_failed_login_keeps_hash():
    old = bcrypt.hashpw(b"secret", bcrypt.gensalt()).decode()
    user = SimpleNamespace(id=uuid4(), is_active=True, password_hash=old)
    with pytest.raises(auth.HTTPException):
        await _login(user, "wrong")
    assert user.password_hash == old
