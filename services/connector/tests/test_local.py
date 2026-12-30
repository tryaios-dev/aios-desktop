"""IPC-81 / network-allowlist v2: local means on-link, not "a private range" (VAL-14)."""

import ipaddress

from aios_connector.local import is_local

NETS = [ipaddress.ip_network("192.168.43.0/24"), ipaddress.ip_network("fd00:1::/64")]


def test_ipc_81_on_link_is_local() -> None:
    assert is_local("192.168.43.1:51234", NETS)
    assert is_local("192.168.43.200", NETS)
    assert is_local("[fd00:1::5]:4000", NETS)
    assert is_local("[fe80::1%12]:4000", NETS)  # IPv6 link-local


def test_ipc_81_the_phones_mobile_address_is_not_local() -> None:
    # The prototype's finding: the phone's mobile-data address, private but not on-link.
    assert not is_local("10.90.12.34:40000", NETS)
    assert not is_local("100.64.1.1:40000", NETS)
    assert not is_local("8.8.8.8:443", NETS)
    assert not is_local("169.254.3.4:5000", NETS)
    assert not is_local("relay", NETS)
    assert not is_local("127.0.0.1:5000", NETS)
