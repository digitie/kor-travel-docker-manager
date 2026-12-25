"""PinVi 관리자 로그인 설정의 모양을 PinVi API나 웹을 만들기 전에 본다.

웹 서버는 관리 요청에 내부 비밀(`PINVI_ADMIN_PROXY_SECRET`)을 붙이고 API가 그것을 확인한다. 비었거나 잘못됐으면 API는 뜨고
관리 기능만 닫힌다. 배포한 뒤에야 알게 되지 않도록 잘못된 값을 여기서 막는다. 빈 값은 지나간다. 로그인 기능이 있는 웹 이미지에
값이 꼭 있어야 하는지는 `ui_password_store`의 관문이 본다.
"""

from __future__ import annotations

import hmac
import re
from collections.abc import Callable, Iterable, Mapping
from typing import Any, Final
from urllib.parse import urlsplit

PINVI_API: Final = "pinvi-api"
PINVI_WEB: Final = "pinvi-web"
PROXY_SECRET_ENV: Final = "PINVI_ADMIN_PROXY_SECRET"
SESSION_SECRET_ENV: Final = "PINVI_ADMIN_UI_SESSION_SECRET"
#: 관리 화면만 여는 웹. 같은 이미지이고 `PINVI_WEB_SURFACE=public`일 때만 있다(docs/ui-password.md 3.9).
PINVI_ADMIN_WEB: Final = "pinvi-admin-web"
SURFACE_ENV: Final = "PINVI_WEB_SURFACE"
SPLIT_ORIGIN_ENV: Final = "PINVI_ADMIN_WEB_ORIGIN"
#: 공개 웹에 하나라도 값이 있으면 `public`으로 뜨지 않는 변수 → 비우는 방법.
_ADMIN_ONLY: Final = {
    "PINVI_ADMIN_UI_PASSWORD_DB": "delete its line",
    **dict.fromkeys(("PINVI_ADMIN_UI_PASSWORD_HASH", "PINVI_ADMIN_UI_SESSION_SECRET", "PINVI_ADMIN_PROXY_SECRET"),
                    "add an empty PINVI_WEB_ADMIN_VALUES= line"),
}
_STORE_ROOT: Final = "/var/lib/kor-travel/pinvi-ui"
_STORE_VOLUME: Final = "kor-travel-pinvi-ui-auth"
HOPS_ENV: Final = "PINVI_ADMIN_UI_TRUSTED_PROXY_HOPS"
ORIGINS_ENV: Final = "PINVI_ADMIN_UI_PUBLIC_ORIGINS"
_SECRET: Final = re.compile(r"[!-~]{32,512}")


def _is_origin(text: str) -> bool:
    try:
        parsed = urlsplit(text)
        _ = parsed.port
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and bool(parsed.hostname) and text == f"{parsed.scheme}://{parsed.netloc}" and (
        "@" not in parsed.netloc and "*" not in parsed.netloc)


def is_split(values: Mapping[str, Any]) -> bool:
    """공개 웹에서 관리 화면을 뺀 구성인가. `values`는 root `.env`나 pinvi-web의 환경이다."""

    return str(values.get(SURFACE_ENV) or "").strip() == "public"


def _values(document: Mapping[str, Any], name: str) -> dict[str, str]:
    environment = ((document.get("services") or {}).get(name) or {}).get("environment") or {}
    if not isinstance(environment, Mapping):
        environment = dict(str(item).partition("=")[::2] for item in environment)
    # 렌더는 값 속 `$`를 `$$`로 적는다.
    return {str(key): str(value or "").replace("$$", "$").strip() for key, value in environment.items()}


def admin_web(document: Mapping[str, Any]) -> str:
    """관리 화면을 여는 서비스."""

    return PINVI_ADMIN_WEB if is_split(_values(document, PINVI_WEB)) else PINVI_WEB


def _surface_problems(document: Mapping[str, Any], services: set[str]) -> list[str]:
    """앱이 뜨지 않거나 관리 화면이 두 곳에 열리는 구성."""

    web = _values(document, PINVI_WEB)
    surface, found = web.get(SURFACE_ENV, ""), []
    if surface not in {"", "all", "public"}:
        found.append(f"{SURFACE_ENV} must be empty, all or public")
    if PINVI_ADMIN_WEB in services and surface != "public":
        found.append(f"{PINVI_ADMIN_WEB} needs {SURFACE_ENV}=public, otherwise two containers open the admin screens")
    if PINVI_WEB in services and surface == "public":
        found += [f"{SURFACE_ENV}=public needs an empty {name} in {PINVI_WEB}: {how}"
                  for name, how in _ADMIN_ONLY.items() if web.get(name)]
        mounts = ((document.get("services") or {}).get(PINVI_WEB) or {}).get("volumes") or ()
        if any(isinstance(item, Mapping) and item.get("target") == _STORE_ROOT and item.get("source") == _STORE_VOLUME
               for item in mounts):
            found.append(f"{SURFACE_ENV}=public must not mount the password store: set PINVI_WEB_AUTH_VOLUME=kor-travel-pinvi-web-empty")
    return found


def pairing_problems(document: Mapping[str, Any], services: Iterable[str], admin_running: Callable[[], bool]) -> list[str]:
    """공개 웹만 만들면 관리 화면이 두 곳에 열리거나 어디에도 열리지 않는 경우. 재구축은 둘을 함께 만들어 걸리지 않는다."""

    created = set(services)
    if PINVI_WEB not in created or PINVI_ADMIN_WEB in created:
        return []
    split = is_split(_values(document, PINVI_WEB))
    if split == admin_running():
        return []
    if split:
        return [f"{SURFACE_ENV}=public but {PINVI_ADMIN_WEB} is not running: use pinvi-pair rebuild-pinned (docs/ui-password.md 3.9)"]
    return [f"{PINVI_ADMIN_WEB} is still running: remove its container first (docs/ui-password.md 3.9)"]


def problems(document: Mapping[str, Any], services: Iterable[str]) -> list[str]:
    """`services`에 든 PinVi API와 웹의 설정 문제. 변수 이름만 싣고 값은 싣지 않는다."""

    found: list[str] = []
    selected = {PINVI_API, PINVI_WEB, PINVI_ADMIN_WEB} & set(services)
    if selected:
        found += _surface_problems(document, selected)
    for name in selected:
        values = {**dict.fromkeys((PROXY_SECRET_ENV, SESSION_SECRET_ENV, HOPS_ENV, ORIGINS_ENV, SPLIT_ORIGIN_ENV), ""),
                  **_values(document, name)}
        proxy, session = values[PROXY_SECRET_ENV], values[SESSION_SECRET_ENV]
        found += [f"{key} must be 32-512 printable characters without spaces"
                  for key in (PROXY_SECRET_ENV, SESSION_SECRET_ENV) if values[key] and not _SECRET.fullmatch(values[key])]
        if proxy and hmac.compare_digest(proxy.encode(), session.encode()):
            found.append(f"{PROXY_SECRET_ENV} must differ from {SESSION_SECRET_ENV}")
        # 앱은 범위 밖의 단 수를 0으로, 잘못된 주소를 없는 것으로 읽는다. 켰다고 믿고 꺼진 채 두지 않게 여기서 막는다.
        if values[HOPS_ENV] not in {"", *map(str, range(17))}:
            found.append(f"{HOPS_ENV} must be an integer from 0 to 16")
        if values[ORIGINS_ENV] and not all(_is_origin(item.strip()) for item in values[ORIGINS_ENV].split(",")):
            found.append(f"{ORIGINS_ENV} must list http(s) origins separated by commas")
        if values[SPLIT_ORIGIN_ENV] and not _is_origin(values[SPLIT_ORIGIN_ENV]):
            found.append(f"{SPLIT_ORIGIN_ENV} must be one http(s) origin without a trailing slash")
    return sorted(set(found))
