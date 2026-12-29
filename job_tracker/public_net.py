"""Connections that only ever reach the internet: never this Mac, never a device on the home network.

For links Kumal pastes and companies' own sites, where a stranger chooses the address. A name can be made to
point somewhere else between a check and the connection, so here they're one step: the name is looked up once,
every address it gives is checked, and the connection goes to one of those very addresses. Redirects,
robots.txt and second tries are new connections, so they're checked the same way.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Iterable
from typing import Any

import httpcore
import httpx

Address = ipaddress.IPv4Address | ipaddress.IPv6Address

_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_INTERNET_V6 = ipaddress.ip_network("2000::/3")
"""All of IPv6's internet is in here."""


def is_global(address: Address) -> bool:
    if isinstance(address, ipaddress.IPv6Address):
        if address in _NAT64:  # an IPv4 address in an IPv6 one
            address = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
        elif address.ipv4_mapped:
            address = address.ipv4_mapped
        elif address not in _INTERNET_V6:
            return False
    return address.is_global and not address.is_multicast


def _our_address(to: Address) -> Address | None:
    """Which of this Mac's addresses it would use to reach that one. Nothing is sent: a UDP socket only asks the system."""
    family = socket.AF_INET6 if to.version == 6 else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_DGRAM) as s:
            s.connect((str(to), 443))
            return ipaddress.ip_address(s.getsockname()[0].partition("%")[0])
    except (OSError, ValueError):
        return None


def may_connect(address: Address) -> bool:
    """Out on the internet, and not beside us: with IPv6, a printer at home can have an internet address too.
    A home gets a /56 at most places, so that much of our own is refused. The home's one IPv4 address on the internet can't be told from any other."""
    if not is_global(address):
        return False
    ours = _our_address(address)
    return ours is None or ours.version != address.version or address not in ipaddress.ip_network((ours, 56 if ours.version == 6 else 24), strict=False)


def _checked(host: str, port: int) -> list[str]:
    """The addresses a name points at, or none if any of them may not be connected to."""
    found = dict.fromkeys(str(info[4][0]) for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
    return list(found) if all(may_connect(ipaddress.ip_address(a.partition("%")[0])) for a in found) else []


def is_public(host: str) -> bool:
    """A first look, so a refusal has its own reason. What protects is the connection (PublicTransport)."""
    try:
        return bool(_checked(host, 443))
    except (OSError, ValueError):
        return False


class _PublicBackend(httpcore.SyncBackend):
    def connect_tcp(
        self, host: str, port: int, timeout: float | None = None, local_address: str | None = None, socket_options: Iterable[Any] | None = None
    ) -> httpcore.NetworkStream:
        try:
            addresses = _checked(host, port)
        except (OSError, ValueError) as exc:
            raise httpcore.ConnectError("the site's name couldn't be looked up") from exc
        failed: Exception = httpcore.ConnectError("its address is on this computer or the home network")
        for address in addresses:
            try:
                return super().connect_tcp(address, port, timeout, local_address, socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                failed = exc
        raise failed


class PublicTransport(httpx.HTTPTransport):
    """For an httpx client. The certificate is still checked against the site's name. Giving a client a
    transport also turns off proxies from the environment, which would connect for us, unchecked."""

    def __init__(self) -> None:
        super().__init__()
        self._pool.close()
        self._pool = httpcore.ConnectionPool(ssl_context=httpx.create_ssl_context(), keepalive_expiry=5.0, network_backend=_PublicBackend())
