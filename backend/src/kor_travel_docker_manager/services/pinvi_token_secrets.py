"""PinVi API를 만들거나 다시 만들기 전에 MCP 토큰 서명 키와 forest 연결 설정, 지표 토큰을 본다.

compose는 이 값을 `:?`로 요구하지 않는다. `:?`는 파일 전체를 보간할 때 걸려, PinVi를 돌리지 않는 호스트와 다른 앱의
명령까지 멈춘다. 대신 **`pinvi-api` 컨테이너를 만드는 명령만** 그 명령의 렌더로 검사한다
(`h1_preflight.assert_render_capabilities` — ensure·recreate·release candidate·pinned rebuild가 모두 지난다). 재구축은
오래 걸리는 준비 전에 한 번 더 먼저 본다(`ComposeService.rebuild_pinned_runtime`).

forest는 주소와 토큰이 모두 비어 있으면 꺼진 것이고 정상이다. 하나만 있으면 PinVi가 오류 없이 꺼진 채 뜨므로 여기서 막는다.

지표 토큰은 없으면 통과한다. 이 이름 없이 뜬 컨테이너로 되돌리는 길을 막지 않기 위해서다. 적혀 있는데 쓸 수 없는 값이면 막는다.
"""

from __future__ import annotations

import hmac
import re
from collections.abc import Iterable, Mapping
from typing import Any, Final

from ._common.web.metrics_auth import is_usable_metrics_token

PINVI_API: Final = "pinvi-api"
ACCESS_KEY_ENV: Final = "PINVI_JWT_SECRET_KEY"
MCP_KEY_ENV: Final = "PINVI_MCP_JWT_SECRET"
#: PinVi `Settings.pinvi_mcp_jwt_secret`의 `min_length`와 같다.
MIN_LENGTH: Final = 32
METRICS_TOKEN_ENV: Final = "PINVI_METRICS_TOKEN"
FOREST_URL_ENV: Final = "PINVI_KOR_TRAVEL_FOREST_BASE_URL"
FOREST_TOKEN_ENV: Final = "PINVI_KOR_TRAVEL_FOREST_SERVICE_TOKEN"
#: 같은 값이면 PinVi가 뜨지 않는다(PinVi `Settings._validate_kor_travel_forest_service_token`).
_FOREST_TOKEN_MUST_DIFFER_FROM: Final = (
    "PINVI_KOR_TRAVEL_MAP_SERVICE_TOKEN",
    "PINVI_KOR_TRAVEL_GEO_API_KEY",
    "PINVI_KOR_TRAVEL_TRANSPORT_SERVICE_TOKEN",
    "PINVI_KOR_TRAVEL_WEATHER_SERVICE_TOKEN",
)
_METRICS_TOKEN_MUST_DIFFER_FROM: Final = (
    ACCESS_KEY_ENV,
    MCP_KEY_ENV,
    "PINVI_ADMIN_PROXY_SECRET",
    "PINVI_TELEGRAM_PLANNER_KEY",
    *_FOREST_TOKEN_MUST_DIFFER_FROM,
    FOREST_TOKEN_ENV,
)
#: 이 문구가 든 값은 예시로 본다.
_PLACEHOLDER: Final = "change-me"
#: 공개 저장소의 예시·시험 설정에 적힌 값 가운데 위 문구가 없는 것(소문자). 누구나 알 수 있어 서명 키로 쓸 수 없다.
_PUBLISHED_VALUES: Final = frozenset({
    "pinvi-smoke-jwt-secret-32-bytes-minimum",
    "pinvi-ci-jwt-secret-32-bytes-minimum-aaaa",
    "pinvi-test-jwt-secret-32bytes-minimum-aaaa",
    "pinvi-local-jwt-secret-32-bytes-minimum",
    "tripmate-smoke-jwt-secret-32-bytes-minimum",
    "tripmate-ci-jwt-secret-32-bytes-minimum-aaaa",
})


def _value(environment: Mapping[str, Any], name: str) -> str:
    value = environment.get(name)
    # 렌더는 값 속 `$`를 `$$`로 적는다. 컨테이너가 받을 값으로 되돌려 센다.
    return "" if value is None else str(value).replace("$$", "$")


def _forest_problems(environment: Mapping[str, Any]) -> list[str]:
    """PinVi와 같은 규칙이다. 앞뒤 공백은 PinVi가 지우고 읽는다."""

    url, token = (_value(environment, name).strip() for name in (FOREST_URL_ENV, FOREST_TOKEN_ENV))
    if not url and not token:
        return []
    if not url or not token:
        return [f"{FOREST_URL_ENV} and {FOREST_TOKEN_ENV} must be set together"]
    found = []
    if not url.lower().startswith(("http://", "https://")):
        found.append(f"{FOREST_URL_ENV} must start with http:// or https://")
    if not re.fullmatch(r"[!-~]{32,512}", token):
        found.append(f"{FOREST_TOKEN_ENV} must be 32-512 printable characters without spaces")
    found += [f"{FOREST_TOKEN_ENV} must differ from {name}" for name in _FOREST_TOKEN_MUST_DIFFER_FROM
              if hmac.compare_digest(token.encode(), _value(environment, name).strip().encode())]
    return found


def _metrics_problems(environment: Mapping[str, Any]) -> list[str]:
    token = _value(environment, METRICS_TOKEN_ENV)
    if not token:
        return []
    if not is_usable_metrics_token(token):
        return [f"{METRICS_TOKEN_ENV} must be at least {MIN_LENGTH} printable ASCII characters without spaces"]
    return [f"{METRICS_TOKEN_ENV} must differ from {name}" for name in _METRICS_TOKEN_MUST_DIFFER_FROM
            if hmac.compare_digest(token.encode(), _value(environment, name).strip().encode())]


def problems(document: Mapping[str, Any], services: Iterable[str]) -> list[str]:
    """`services`에 `pinvi-api`가 있을 때 그 렌더의 MCP 키, forest 설정, 지표 토큰의 문제. 문제에는 변수 이름만 싣고 값은 싣지 않는다.

    이름이 없는 것도 빈 값과 같이 거절한다. `apply-core-candidate pinvi`는 도는 컨테이너의 환경을 옮기므로, 키 없이 뜬
    컨테이너에서는 이름이 빠진 문서가 나오고 그대로 띄우면 PinVi가 개발용 기본값으로 뜬다.
    """

    if PINVI_API not in set(services):
        return []
    service = (document.get("services") or {}).get(PINVI_API) or {}
    environment = service.get("environment") or {}
    if not isinstance(environment, Mapping):
        environment = dict(str(item).partition("=")[::2] for item in environment)
    found = [*_forest_problems(environment), *_metrics_problems(environment)]
    secret = _value(environment, MCP_KEY_ENV)
    if not secret:
        return [f"{MCP_KEY_ENV} must be set", *found]
    if len(secret) < MIN_LENGTH:
        found.append(f"{MCP_KEY_ENV} must contain at least {MIN_LENGTH} characters")
    if any(character.isspace() for character in secret):
        found.append(f"{MCP_KEY_ENV} must not contain whitespace")
    if _PLACEHOLDER in secret.casefold() or secret.casefold() in _PUBLISHED_VALUES:
        found.append(f"{MCP_KEY_ENV} must not be a published example value")
    if hmac.compare_digest(secret.encode(), _value(environment, ACCESS_KEY_ENV).encode()):
        found.append(f"{MCP_KEY_ENV} must differ from {ACCESS_KEY_ENV}")
    return found
