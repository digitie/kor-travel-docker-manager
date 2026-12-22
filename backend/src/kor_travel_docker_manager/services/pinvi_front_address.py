"""PinVi API를 만들기 전에 앞단 주소 목록의 형식을 본다.

uvicorn은 이 목록에 있는 상대가 보낸 `X-Forwarded-For`만 믿는다. `*`나 대역을 넣으면 그 안의 누구든 접속 주소를 꾸밀 수
있으므로 주소를 하나씩만 받는다. uvicorn은 잘못 적은 주소를 알리지 않고 무시하므로 오타도 여기서 멈춘다. uvicorn에는 같은 값을
정하는 다른 이름(`UVICORN_FORWARDED_ALLOW_IPS`, `--forwarded-allow-ips`)이 있고 그쪽이 이기므로 함께 쓰지 못하게 한다.
`pinvi-api`를 만드는 명령만 검사한다(`pinvi_token_secrets`와 같은 자리).
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable, Mapping
from typing import Any, Final

PINVI_API: Final = "pinvi-api"
CONTAINER_ENV: Final = "FORWARDED_ALLOW_IPS"
ROOT_ENV: Final = "PINVI_API_FORWARDED_ALLOW_IPS"
_OVERRIDE_ENV: Final = "UVICORN_FORWARDED_ALLOW_IPS"
_OVERRIDE_OPTION: Final = "--forwarded-allow-ips"


def _is_single_peer(text: str) -> bool:
    """한 상대의 접속 주소로 나올 수 있는 표기인가. 나올 수 없는 표기는 uvicorn이 조용히 무시한다."""

    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return False
    if address.is_unspecified or address.is_multicast:
        return False
    return not (isinstance(address, ipaddress.IPv6Address) and (address.ipv4_mapped or address.scope_id))


def problems(document: Mapping[str, Any], services: Iterable[str]) -> list[str]:
    """`services`에 `pinvi-api`가 있을 때 그 렌더의 문제. 문제에는 변수 이름만 싣고 값은 싣지 않는다.

    이름이 없으면 uvicorn 기본값(loopback)이므로 지나간다. `apply-core-candidate pinvi`는 도는 컨테이너의 환경을 옮겨,
    이 배선 전에 만든 컨테이너에서는 이름이 없는 문서가 나온다.
    """

    if PINVI_API not in set(services):
        return []
    service = (document.get("services") or {}).get(PINVI_API) or {}
    environment = service.get("environment") or {}
    if not isinstance(environment, Mapping):
        environment = dict(str(item).partition("=")[::2] for item in environment)
    found = []
    if _OVERRIDE_ENV in environment:
        found.append(f"{_OVERRIDE_ENV} must not be set; use {ROOT_ENV}")
    if any(_OVERRIDE_OPTION in str(service.get(name) or "") for name in ("entrypoint", "command")):
        found.append(f"{PINVI_API} command must not use {_OVERRIDE_OPTION}; use {ROOT_ENV}")
    value = environment.get(CONTAINER_ENV)
    if value is not None and not all(_is_single_peer(item.strip()) for item in str(value).split(",")):
        found.append(f"{ROOT_ENV} must list single IP addresses separated by commas")
    return found
