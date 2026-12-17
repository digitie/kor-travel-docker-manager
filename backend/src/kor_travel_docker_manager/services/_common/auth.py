# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""인증 비교와 직접 연결한 피어의 허용 대역 검사. 헤더와 권한 정책은 앱이 정한다."""

import hmac
from collections.abc import Callable, Iterable
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network, ip_address, ip_network


def is_loopback_peer(peer: str | None) -> bool:
    """전달 헤더를 해석하지 않고 직접 연결 주소의 loopback 여부만 확인한다."""
    try:
        return peer is not None and ip_address(peer).is_loopback
    except ValueError:
        return False


def peer_in_networks(
    peer: str | IPv4Address | IPv6Address | None,
    networks: Iterable[str | IPv4Network | IPv6Network],
    *,
    on_invalid_cidr: Callable[[str], None] | None = None,
) -> bool:
    """직접 연결 주소만 검사한다. 잘못된 CIDR은 건너뛰고 필요하면 앱에 알린다."""
    if peer is None:
        return False
    try:
        address = ip_address(peer) if isinstance(peer, str) else peer
    except ValueError:
        return False
    for entry in networks:
        if isinstance(entry, str):
            try:
                network = ip_network(entry, strict=False)
            except ValueError:
                if on_invalid_cidr is not None:
                    on_invalid_cidr(entry)
                continue
        else:
            network = entry
        if address in network:
            return True
    return False


def constant_time_equal(actual: str | bytes, expected: str | bytes) -> bool:
    """ASCII 문자열 또는 바이트를 변환 없이 비교한다. 비ASCII 헤더는 거부한다."""
    if isinstance(actual, str) and isinstance(expected, str):
        return actual.isascii() and expected.isascii() and hmac.compare_digest(actual, expected)
    if isinstance(actual, bytes) and isinstance(expected, bytes):
        return hmac.compare_digest(actual, expected)
    return False
