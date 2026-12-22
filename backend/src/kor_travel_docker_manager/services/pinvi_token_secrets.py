"""PinVi API를 만들거나 다시 만들기 전에 MCP 토큰 서명 키를 본다.

compose는 이 값을 `:?`로 요구하지 않는다. `:?`는 파일 전체를 보간할 때 걸려, PinVi를 돌리지 않는 호스트와 다른 앱의
명령까지 멈춘다. 대신 **`pinvi-api` 컨테이너를 만드는 명령만** 그 명령의 렌더로 검사한다
(`h1_preflight.assert_render_capabilities` — ensure·recreate·release candidate·pinned rebuild가 모두 지난다). 재구축은
오래 걸리는 준비 전에 한 번 더 먼저 본다(`ComposeService.rebuild_pinned_runtime`).
"""

from __future__ import annotations

import hmac
from collections.abc import Iterable, Mapping
from typing import Any, Final

PINVI_API: Final = "pinvi-api"
ACCESS_KEY_ENV: Final = "PINVI_JWT_SECRET_KEY"
MCP_KEY_ENV: Final = "PINVI_MCP_JWT_SECRET"
#: PinVi `Settings.pinvi_mcp_jwt_secret`의 `min_length`와 같다.
MIN_LENGTH: Final = 32


def _value(environment: Mapping[str, Any], name: str) -> str:
    value = environment.get(name)
    # 렌더는 값 속 `$`를 `$$`로 적는다. 컨테이너가 받을 값으로 되돌려 센다.
    return "" if value is None else str(value).replace("$$", "$")


def problems(document: Mapping[str, Any], services: Iterable[str]) -> list[str]:
    """`services`에 `pinvi-api`가 있을 때 그 렌더의 MCP 키 문제. 문제에는 변수 이름만 싣고 값은 싣지 않는다.

    설치된 compose는 이름을 늘 렌더하므로 root `.env`에 값이 없으면 **빈 값**으로 나타난다. 이름 자체가 없는 문서는
    이 계약 전에 뜬 컨테이너의 환경을 그대로 되살리는 복구다(`service_release_pinvi_candidate`의 rollback) — 막으면
    실패한 교체를 되돌리지 못하므로 지나간다.
    """

    if PINVI_API not in set(services):
        return []
    service = (document.get("services") or {}).get(PINVI_API) or {}
    environment = service.get("environment") or {}
    if not isinstance(environment, Mapping):
        environment = dict(str(item).partition("=")[::2] for item in environment)
    if MCP_KEY_ENV not in environment:
        return []
    secret = _value(environment, MCP_KEY_ENV)
    if not secret:
        return [f"{MCP_KEY_ENV} must be set"]
    found = []
    if len(secret) < MIN_LENGTH:
        found.append(f"{MCP_KEY_ENV} must contain at least {MIN_LENGTH} characters")
    if any(character.isspace() for character in secret):
        found.append(f"{MCP_KEY_ENV} must not contain whitespace")
    if hmac.compare_digest(secret.encode(), _value(environment, ACCESS_KEY_ENV).encode()):
        found.append(f"{MCP_KEY_ENV} must differ from {ACCESS_KEY_ENV}")
    return found
