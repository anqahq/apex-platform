"""Redis-backed fixed-window rate limiting FastAPI dependencies.

Each factory returns a FastAPI dependency (async callable) that raises 429 when
the limit is exceeded. Uses the existing app.state.redis client — no new library.

Fixed-window semantics: counter resets at the end of each `window` second window.
Good enough for these limits; a sliding window would be more accurate but is not
worth the complexity at this scale.

Graceful degradation: if app.state.redis is None (memory-mode dev), all checks
are skipped — no error, no blocking.
"""

from uuid import UUID

from fastapi import Depends, HTTPException, Request, status

from apex.core.client_ip import get_client_ip


def _get_redis(request: Request):
    return getattr(request.app.state, "redis", None)


async def _check(redis, key: str, limit: int, window: int) -> None:
    """Increment the counter and raise 429 if limit is exceeded."""
    count = await redis.incr(key)
    if count == 1:
        await redis.expire(key, window)
    if count > limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests.",
            headers={"Retry-After": str(window)},
        )


def ip_rate_limit(limit: int, window: int, prefix: str):
    """Rate limit by client IP address.

    Args:
        limit:  max requests allowed in the window
        window: window length in seconds
        prefix: key namespace (e.g. "auth_login")
    """
    async def dependency(request: Request) -> None:
        redis = _get_redis(request)
        if redis is None:
            return
        ip = get_client_ip(request) or "unknown"
        await _check(redis, f"rl:{prefix}:{ip}", limit, window)

    return dependency


def user_rate_limit(limit: int, window: int, prefix: str):
    """Rate limit by authenticated user ID (extracted from JWT).

    Args:
        limit:  max requests allowed in the window
        window: window length in seconds
        prefix: key namespace (e.g. "chat")
    """
    from apex.api.dependencies import get_current_user_from_token  # local to avoid circular

    async def dependency(
        request: Request,
        user_data: dict = Depends(get_current_user_from_token),
    ) -> None:
        redis = _get_redis(request)
        if redis is None:
            return
        user_id = user_data.get("sub", "unknown")
        await _check(redis, f"rl:{prefix}:user:{user_id}", limit, window)

    return dependency


def org_rate_limit(limit: int, window: int, prefix: str):
    """Rate limit by authenticated org ID (extracted from JWT).

    Args:
        limit:  max requests allowed in the window
        window: window length in seconds
        prefix: key namespace (e.g. "doc_upload")
    """
    from apex.api.dependencies import get_current_user_from_token  # local to avoid circular

    async def dependency(
        request: Request,
        user_data: dict = Depends(get_current_user_from_token),
    ) -> None:
        redis = _get_redis(request)
        if redis is None:
            return
        org_id = user_data.get("org_id", "unknown")
        await _check(redis, f"rl:{prefix}:org:{org_id}", limit, window)

    return dependency


def principal_org_rate_limit(limit: int, window: int, prefix: str):
    """Like `org_rate_limit`, for routes that accept an API key as well as a JWT (keyed by the caller's org)."""
    from apex.api.dependencies import get_current_principal  # local to avoid circular

    async def dependency(request: Request, principal: dict = Depends(get_current_principal)) -> None:
        redis = _get_redis(request)
        if redis is None:
            return
        await _check(redis, f"rl:{prefix}:org:{principal.get('org_id', 'unknown')}", limit, window)

    return dependency


async def check_api_key_rate_limit(
    redis,
    api_key_id: UUID,
    limit_per_min: int,
) -> None:
    """Fixed-window rate limit keyed by api_key_id, 60-second window.

    Higher ceiling than public tokens — machine clients need more headroom.
    Silently skips if redis is None (memory-mode dev).
    """
    if redis is None:
        return
    key = f"rl:apikey:{api_key_id}"
    count = await redis.incr(key)
    if count == 1:
        await redis.expire(key, 60)
    if count > limit_per_min:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded for this API key.",
            headers={
                "Retry-After": "60",
                "X-RateLimit-Limit": str(limit_per_min),
                "X-RateLimit-Remaining": "0",
                "X-RateLimit-Reset": "60",
            },
        )


async def check_public_token_rate_limit(
    redis,
    agent_id: UUID,
    token_id: UUID,
    limit_per_min: int,
) -> None:
    """Fixed-window rate limit keyed by (agent_id, token_id), 60-second window.

    Raises 429 with Retry-After and X-RateLimit-* headers when exceeded.
    Silently skips if redis is None (memory-mode dev).
    """
    if redis is None:
        return
    key = f"rl:pub:agent:{agent_id}:token:{token_id}"
    count = await redis.incr(key)
    if count == 1:
        await redis.expire(key, 60)
    if count > limit_per_min:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded for this token.",
            headers={
                "Retry-After": "60",
                "X-RateLimit-Limit": str(limit_per_min),
                "X-RateLimit-Remaining": "0",
                "X-RateLimit-Reset": "60",
            },
        )
