"""Keeps requests to user-supplied URLs on the public internet.

Users choose URLs for imports and callbacks, and the worker usually sits on the
network where the database, storage and other internal services are. A host may
only be contacted when every address it resolves to is public, and the connection
goes to the address that was checked, so a second DNS answer cannot send it
somewhere else.

- `checked_targets` does this for httpx requests.
- `public_addresses_only` does it for blocking code that opens its own
  connections (yt-dlp).
"""

import asyncio
import ipaddress
import socket
import threading
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from typing import Any

import httpx

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
Resolver = Callable[[str, int], Awaitable[list[IPAddress]]]
# URL, extra headers and request extensions for one checked address
Target = tuple[httpx.URL, dict[str, str], dict[str, Any]]


class AddressRefused(Exception):
    """The URL may not be requested at all; another attempt would not help."""


def is_public_address(address: IPAddress) -> bool:
    if address.version == 6 and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.is_global and not address.is_multicast


async def resolve_host(host: str, port: int) -> list[IPAddress]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(ipaddress.ip_address(info[4][0]) for info in infos))


async def checked_targets(
    raw_url: str | httpx.URL,
    resolver: Resolver = resolve_host,
    *,
    allow_private: bool = False,
) -> list[Target]:
    """The URLs to try in order, with the Host header and TLS name each needs.

    One per checked address: pinning bypasses the HTTP client's own fallback
    across the addresses of a name. Raises AddressRefused, or OSError when the
    name does not resolve.
    """

    try:
        url = httpx.URL(raw_url)
    except Exception:
        raise AddressRefused("the URL is not valid") from None
    if url.scheme not in ("http", "https") or not url.raw_host:
        raise AddressRefused("the URL must be an http or https URL")
    if allow_private:
        return [(url, {}, {})]

    host = url.raw_host.decode("ascii")
    try:
        addresses = [ipaddress.ip_address(url.host)]
    except ValueError:
        port = url.port or (443 if url.scheme == "https" else 80)
        # gaierror is an OSError: callers retry it like a network error
        addresses = await resolver(host, port)
        if not addresses:
            raise OSError(f"{host} did not resolve") from None
    if not all(is_public_address(address) for address in addresses):
        raise AddressRefused(f"{host} is not a public address")
    if str(addresses[0]) == url.host:
        return [(url, {}, {})]
    extensions = {"sni_hostname": host} if url.scheme == "https" else {}
    return [
        (
            url.copy_with(host=str(address)),
            {"Host": url.netloc.decode("ascii")},
            extensions,
        )
        for address in addresses
    ]


_guard = threading.local()
_getaddrinfo = socket.getaddrinfo


def _public_getaddrinfo(host, *args, **kwargs):
    infos = _getaddrinfo(host, *args, **kwargs)
    if getattr(_guard, "active", False):
        for info in infos:
            # The zone of a link-local IPv6 address (fe80::1%eth0) is not part of it
            address = ipaddress.ip_address(str(info[4][0]).partition("%")[0])
            if not is_public_address(address):
                raise socket.gaierror(
                    socket.EAI_NONAME,
                    f"{host} is not a public address",
                )
    return infos


@contextmanager
def public_addresses_only() -> Iterator[None]:
    """Name lookups of this thread fail unless every address is public.

    Works for code that connects to what socket.getaddrinfo returns, as yt-dlp
    does; other threads (database, storage) are not affected.
    """

    socket.getaddrinfo = _public_getaddrinfo
    previous = getattr(_guard, "active", False)
    _guard.active = True
    try:
        yield
    finally:
        _guard.active = previous
