"""SSRF guard for caller-chosen provider base URLs.

``check_url`` is pure: DNS resolution is injected. Always blocked: link-local, cloud
metadata, unspecified, multicast/reserved addresses. Loopback, private ranges and bare
single-label hostnames (compose service names) need ``allow_private``.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Callable
from urllib.parse import urlparse

BLOCKED_MESSAGE = "The base URL points to a blocked address."
INVALID_MESSAGE = "The base URL is not valid."

PRIVATE_URL_PROVIDERS = frozenset({"ollama", "openai_compatible"})
METADATA_HOSTS = frozenset({"metadata.google.internal", "metadata", "instance-data"})
METADATA_IPS = frozenset(
    ipaddress.ip_address(a) for a in ("169.254.169.254", "fd00:ec2::254", "100.100.100.200")
)

Resolver = Callable[[str], list[str]]


class UrlBlockedError(ValueError):
    """The URL is not allowed; ``str(error)`` is a fixed, safe message."""


def system_resolver(host: str) -> list[str]:
    try:
        return sorted({str(info[4][0]) for info in socket.getaddrinfo(host, None)})
    except (socket.gaierror, UnicodeError):
        return []


def _unwrap(ip: ipaddress.IPv4Address | ipaddress.IPv6Address):
    mapped = getattr(ip, "ipv4_mapped", None)
    return mapped or ip


def _always_blocked(ip) -> bool:
    ip = _unwrap(ip)
    return (
        ip in METADATA_IPS
        or ip.is_link_local
        or ip.is_unspecified
        or ip.is_multicast
        or (ip.is_reserved and not ip.is_loopback)
    )


def _is_internal(ip) -> bool:
    return not _unwrap(ip).is_global


def private_urls_allowed(provider: str, flag: bool) -> bool:
    return flag and provider.lower() in PRIVATE_URL_PROVIDERS


def check_url(
    url: str,
    *,
    allow_private: bool,
    resolver: Resolver = system_resolver,
) -> None:
    """Raise ``UrlBlockedError`` unless ``url`` is safe to call.

    Unresolvable hosts pass (the HTTP call fails on its own); every A/AAAA record is checked.
    """
    try:
        parsed = urlparse(url.strip())
        host = (parsed.hostname or "").rstrip(".").lower()
    except ValueError:
        raise UrlBlockedError(INVALID_MESSAGE) from None
    if parsed.scheme not in ("http", "https") or not host:
        raise UrlBlockedError(INVALID_MESSAGE)
    if host in METADATA_HOSTS:
        raise UrlBlockedError(BLOCKED_MESSAGE)

    try:
        literal = [ipaddress.ip_address(host)]
    except ValueError:
        literal = None
    ips = literal if literal is not None else [
        ipaddress.ip_address(a.split("%")[0]) for a in resolver(host)
    ]
    if any(_always_blocked(ip) for ip in ips):
        raise UrlBlockedError(BLOCKED_MESSAGE)
    single_label = literal is None and "." not in host
    if (single_label or any(_is_internal(ip) for ip in ips)) and not allow_private:
        raise UrlBlockedError(BLOCKED_MESSAGE)


async def check_url_async(
    url: str, *, allow_private: bool, resolver: Resolver = system_resolver
) -> None:
    await asyncio.to_thread(check_url, url, allow_private=allow_private, resolver=resolver)
