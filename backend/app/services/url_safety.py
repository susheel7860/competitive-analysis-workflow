"""Make sure customer-supplied websites point at the public internet (SSRF guard).

n8n fetches these URLs from inside our network. Without this check a caller could make it request internal
services (the database, n8n itself, the backend's internal API) or a cloud metadata address. The workflow only
follows links on the same site, so checking the submitted site is enough for its own pages.
"""

from __future__ import annotations

import asyncio
import ipaddress
from urllib.parse import urlsplit

_BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa", ".intranet", ".corp")


def _ip_is_public(value: str) -> bool:
    ip = ipaddress.ip_address(value)
    return ip.is_global and not ip.is_multicast


def check_public_url(url: str) -> None:
    """Static checks, no network access. Raises ValueError with a user-facing reason."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise ValueError("Website must use http or https")
    if parts.username or parts.password:
        raise ValueError("Website must not contain a username or password")
    if parts.port not in (None, 80, 443):
        raise ValueError("Website must use the standard port (80 or 443)")
    host = (parts.hostname or "").rstrip(".").lower()
    try:
        ipaddress.ip_address(host)
        is_ip = True
    except ValueError:
        is_ip = False
    if is_ip:
        if not _ip_is_public(host):
            raise ValueError("Website must be a public address")
        return
    if "." not in host or host == "localhost" or host.endswith(_BLOCKED_SUFFIXES):
        raise ValueError("Website must be a public domain name")


async def resolves_to_public(url: str, timeout: float = 3.0) -> bool:
    """False if the domain resolves to a private/loopback/link-local address. A name that does not resolve
    is allowed here (n8n simply cannot fetch it, and the run reports the site as skipped)."""
    host = urlsplit(url).hostname or ""
    try:
        infos = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(host, None), timeout)
    except (OSError, asyncio.TimeoutError):
        return True
    return all(_ip_is_public(info[4][0]) for info in infos)
