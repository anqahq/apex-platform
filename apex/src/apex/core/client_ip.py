"""Client IP behind trusted reverse proxies (APEX_TRUSTED_PROXIES)."""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable

from fastapi import Request

from apex.core.config import Network, parse_trusted_proxies, settings

MAX_HOP_LENGTH = 64


def _is_trusted(ip: str, trusted: Iterable[Network]) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr in net for net in trusted)


def _parse_hop(hop: str) -> str | None:
    """Canonical IP of an X-Forwarded-For hop (`[v6]:port` and `v4:port` accepted), or None."""
    if len(hop) > MAX_HOP_LENGTH:
        return None
    if hop.startswith("["):
        host, _, _ = hop[1:].partition("]")
    elif hop.count(":") == 1:
        host = hop.partition(":")[0]
    else:
        host = hop
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return None


def resolve_client_ip(
    peer: str | None, forwarded_for: str | None, trusted: Iterable[Network]
) -> str | None:
    """Direct peer, unless it is a trusted proxy: then the right-most untrusted X-Forwarded-For hop.

    A hop that is not an IP address ends the walk and the peer address is used.
    """
    trusted = tuple(trusted)
    if not peer or not trusted or not _is_trusted(peer, trusted) or not forwarded_for:
        return peer
    hops = [h.strip() for h in forwarded_for.split(",") if h.strip()]
    parsed: str | None = None
    for hop in reversed(hops):
        parsed = _parse_hop(hop)
        if parsed is None:
            return peer
        if not _is_trusted(parsed, trusted):
            return parsed
    return parsed or peer


def get_client_ip(request: Request) -> str | None:
    return resolve_client_ip(
        request.client.host if request.client else None,
        request.headers.get("x-forwarded-for"),
        parse_trusted_proxies(settings.apex_trusted_proxies),
    )
