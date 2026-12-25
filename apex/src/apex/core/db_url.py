"""Database URL helpers."""

_ASYNC_PREFIX = "postgresql+asyncpg://"
_PLAIN_PREFIXES = ("postgresql://", "postgres://")


def to_asyncpg_url(url: str) -> str:
    """Normalise plain `postgresql://` / `postgres://` URLs to the asyncpg driver."""
    for prefix in _PLAIN_PREFIXES:
        if url.startswith(prefix):
            return _ASYNC_PREFIX + url[len(prefix):]
    return url
