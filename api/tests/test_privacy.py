from ipaddress import IPv4Address, ip_interface

import pytest

from gridtrap_api.privacy import mask_ip


@pytest.mark.parametrize(
    ("ip", "expected"),
    [
        ("81.10.20.30", "81.10.20.0/24"),
        ("2001:db8:abcd:12::1", "2001:db8:abcd::/48"),
        ("::ffff:81.10.20.30", "81.10.20.0/24"),
        (IPv4Address("45.200.1.1"), "45.200.1.0/24"),
        (ip_interface("45.200.1.1/32"), "45.200.1.0/24"),
    ],
)
def test_public_network_hides_host_bits(ip, expected):
    assert mask_ip(ip) == expected


def test_prefixes_are_configurable():
    assert mask_ip("81.10.20.30", v4_prefix=16) == "81.10.0.0/16"
    assert mask_ip("2001:db8:abcd:12::1", v6_prefix=32) == "2001:db8::/32"


def test_rejects_non_address():
    with pytest.raises(ValueError):
        mask_ip("not-an-ip")
