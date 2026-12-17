# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""허용 목록에 넣을 설정 한 건을 검증한다. 요청 Origin은 기존처럼 정확히 대조한다."""

import re
from ipaddress import IPv4Address, IPv6Address
from typing import Literal

# URL 파서가 제어 문자를 지우거나 빈 쿼리와 생략된 쿼리를 같게 보기 전에 검사한다.
_ORIGIN = re.compile(
    r"(https?)://(\[[0-9a-f:.]+\]|[a-z0-9.-]+)(?::([0-9]{1,5}))?/?",
    re.ASCII | re.IGNORECASE,
)
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def normalize_origin(
    raw: str, *, http: Literal["deny", "loopback", "allow"] = "deny"
) -> str | None:
    """ASCII 설정값을 브라우저 origin 형식으로 반환한다. 잘못된 입력은 None이다.

    HTTP는 기본 거부한다. loopback은 Transport의 로컬 호스트 세 개만 허용한다.
    설정 분리, 개발 환경 판정, 오류 시 기동 중단 여부는 호출자가 결정한다.
    """
    match = _ORIGIN.fullmatch(raw.strip(" "))
    if not match:
        return None
    scheme, host, port_text = match.groups()
    scheme, host = scheme.lower(), host.lower()
    try:
        if host.startswith("["):
            host = f"[{IPv6Address(host[1:-1])}]"
        else:
            labels = host.split(".")
            if len(host) > 253 or not all(_LABEL.fullmatch(label) for label in labels):
                return None
            # 브라우저가 짧은 정수·8진수·16진수 주소를 다른 IPv4로 해석할 수 있다.
            if re.fullmatch(r"[0-9]+|0x[0-9a-f]*", labels[-1]):
                IPv4Address(host)
    except ValueError:
        return None

    if scheme == "http" and http != "allow":
        if http != "loopback" or host not in {"localhost", "127.0.0.1", "[::1]"}:
            return None
    default = 443 if scheme == "https" else 80
    port = int(port_text) if port_text else default
    if not 1 <= port <= 65535:
        return None
    suffix = "" if port == default else f":{port}"
    return f"{scheme}://{host}{suffix}"
