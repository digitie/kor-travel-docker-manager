"""PinVi API를 만들기 전에 앞단 주소 목록의 형식을 본다.

uvicorn은 이 목록에 있는 상대가 보낸 `X-Forwarded-For`만 믿는다. `*`나 대역을 넣으면 그 안의 누구든 접속 주소를 꾸밀 수
있으므로 주소를 하나씩만 받는다. uvicorn은 잘못 적은 주소를 알리지 않고 무시하므로 오타도 여기서 멈춘다. `pinvi-api`를
만드는 명령만 검사한다(`pinvi_token_secrets`와 같은 자리).
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable, Mapping
from typing import Any, Final

PINVI_API: Final = "pinvi-api"
CONTAINER_ENV: Final = "FORWARDED_ALLOW_IPS"
ROOT_ENV: Final = "PINVI_API_FORWARDED_ALLOW_IPS"
_LOOPBACK: Final = frozenset({ipaddress.ip_address("127.0.0.1"), ipaddress.ip_address("::1")})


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
    value = environment.get(CONTAINER_ENV)
    if value is None:
        return []
    try:
        addresses = {ipaddress.ip_address(item.strip()) for item in str(value).split(",")}
    except ValueError:
        return [f"{ROOT_ENV} must list single IP addresses separated by commas"]
    if not _LOOPBACK <= addresses:
        return [f"{ROOT_ENV} must keep 127.0.0.1 and ::1"]
    return []
