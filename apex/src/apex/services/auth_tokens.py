"""Redis-backed refresh-token store and login brute-force throttle."""

import hashlib
import json
import logging
from typing import Any

from apex.core.config import settings
from apex.core.exceptions import ServiceUnavailableError, TooManyRequestsError
from apex.core.security import create_refresh_token

logger = logging.getLogger(__name__)

_RT_PREFIX = "refresh_token"
_BRUTE_PREFIX = "login_attempts"
_ASSERTION_PREFIX = "saml_assertion"
_ASSERTION_TTL = 86400  # fallback when the assertion has no NotOnOrAfter


def _rt_key(token_hash: str) -> str:
    return f"{_RT_PREFIX}:{token_hash}"


def _brute_key(email: str) -> str:
    return f"{_BRUTE_PREFIX}:{email.lower()}"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class RefreshTokenStore:
    """Refresh tokens by sha256 hash; no-op when Redis is unavailable (redis is None)."""

    def __init__(self, redis: Any | None):
        self.redis = redis

    async def issue(self, user_id: str, org_id: str, role: str, sso: bool = False) -> str:
        token, token_hash = create_refresh_token()
        if self.redis is None:
            logger.warning(
                "Redis unavailable — refresh token issued but not stored; cannot be invalidated"
            )
            return token
        payload = json.dumps({"user_id": user_id, "org_id": org_id, "role": role, "sso": sso})
        ttl = settings.refresh_token_expire_days * 86400
        await self.redis.setex(_rt_key(token_hash), ttl, payload)
        return token

    async def revoke(self, refresh_token: str) -> None:
        if self.redis is None or not refresh_token:
            return
        await self.redis.delete(_rt_key(_hash(refresh_token)))

    async def lookup(self, refresh_token: str) -> dict | None:
        """Stored payload for a refresh token, None if unknown or expired."""
        if self.redis is None:
            raise ServiceUnavailableError("Token refresh requires Redis")
        raw = await self.redis.get(_rt_key(_hash(refresh_token)))
        return json.loads(raw) if raw else None


class AssertionReplayGuard:
    """Remembers SAML assertion ids per org until they can no longer be valid; no-op without Redis."""

    def __init__(self, redis: Any | None):
        self.redis = redis

    async def claim(self, org_id: str, assertion_id: str, ttl: int = _ASSERTION_TTL) -> bool:
        """True the first time an id is seen for the org, False on a repeat (atomic SET NX)."""
        if self.redis is None:
            logger.warning("Redis unavailable — SAML assertion replay protection is off")
            return True
        key = f"{_ASSERTION_PREFIX}:{org_id}:{_hash(assertion_id)}"
        return bool(await self.redis.set(key, "1", ex=ttl, nx=True))


class LoginThrottle:
    def __init__(self, redis: Any | None):
        self.redis = redis

    async def check(self, email: str) -> None:
        if self.redis is None:
            return
        count = await self.redis.get(_brute_key(email))
        if count and int(count) >= settings.login_max_attempts:
            raise TooManyRequestsError(
                f"Too many failed login attempts. Try again in {settings.login_lockout_minutes} minutes."
            )

    async def record_failure(self, email: str) -> None:
        if self.redis is None:
            return
        key = _brute_key(email)
        count = await self.redis.incr(key)
        if count == 1:
            await self.redis.expire(key, settings.login_lockout_minutes * 60)

    async def clear(self, email: str) -> None:
        if self.redis is None:
            return
        await self.redis.delete(_brute_key(email))
