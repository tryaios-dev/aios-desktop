"""Local-only means on-link (network-allowlist v2, IPC-81; ADR 0023, VAL-14).

An address is local when it is in the subnet of one of this computer's own network interfaces,
or IPv6 link-local. A private range alone is not enough: the phone's mobile-data address in the
prototype was 10.90.x.x.
"""

import ipaddress
import socket
from collections.abc import Iterable

import psutil

Network = ipaddress.IPv4Network | ipaddress.IPv6Network


def own_networks() -> list[Network]:
    out: list[Network] = []
    stats = psutil.net_if_stats()
    for name, addrs in psutil.net_if_addrs().items():
        if name in stats and not stats[name].isup:
            continue
        for a in addrs:
            if a.family not in (socket.AF_INET, socket.AF_INET6) or not a.netmask:
                continue
            try:
                ip = ipaddress.ip_address(a.address.split("%")[0])
                if ip.is_loopback:
                    continue
                prefix = (
                    ipaddress.ip_network(f"0.0.0.0/{a.netmask}").prefixlen
                    if ip.version == 4
                    else _v6_prefix(a.netmask)
                )
                out.append(ipaddress.ip_network(f"{ip}/{prefix}", strict=False))
            except ValueError:
                continue
    return out


def _v6_prefix(mask: str) -> int:
    if "/" in mask:
        return int(mask.split("/")[1])
    return bin(int(ipaddress.IPv6Address(mask))).count("1")


def is_local(address: str, networks: Iterable[Network]) -> bool:
    """``address``: an IP, or "ip:port" / "[ip]:port"."""
    host = address
    if host.startswith("["):
        host = host[1 : host.index("]")]
    elif host.count(":") == 1:
        host = host.split(":")[0]
    try:
        ip = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return False
    if ip.version == 6 and ip.is_link_local:
        return True
    if ip.is_loopback or ip.is_unspecified or ip.is_multicast:
        return False
    if ip.version == 4 and ip.is_link_local:  # 169.254: no network was handed out
        return False
    return any(ip.version == n.version and ip in n for n in networks)


def advertised(port: int, networks: Iterable[Network]) -> list[str]:
    """What goes in the QR code: this computer's own IPv4 addresses on its networks."""
    out: list[str] = []
    for addrs in psutil.net_if_addrs().values():
        for a in addrs:
            if a.family != socket.AF_INET:
                continue
            try:
                ip = ipaddress.ip_address(a.address)
            except ValueError:
                continue
            if ip.is_loopback or ip.is_link_local:
                continue
            if is_local(str(ip), networks):
                out.append(f"{ip}:{port}")
    return sorted(set(out))[:16]
