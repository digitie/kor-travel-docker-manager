"""PinVi 관리자 로그인 설정의 모양을 PinVi API나 웹을 만들기 전에 본다.

웹 서버는 관리 요청에 내부 비밀(`PINVI_ADMIN_PROXY_SECRET`)을 붙이고 API가 그것을 확인한다. 비어 있으면 관리 API만 닫히지만,
짧은 값을 넣으면 `pinvi-api`가 뜨지 않아 일반 사용자까지 막힌다. 그래서 빈 값은 지나가고 잘못된 값만 막는다. 로그인 기능이
있는 웹 이미지에 값이 꼭 있어야 하는지는 `ui_password_store`의 관문이 본다.
"""

from __future__ import annotations

import hmac
import re
from collections.abc import Iterable, Mapping
from typing import Any, Final
from urllib.parse import urlsplit

PINVI_API: Final = "pinvi-api"
PINVI_WEB: Final = "pinvi-web"
PROXY_SECRET_ENV: Final = "PINVI_ADMIN_PROXY_SECRET"
SESSION_SECRET_ENV: Final = "PINVI_ADMIN_UI_SESSION_SECRET"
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


def problems(document: Mapping[str, Any], services: Iterable[str]) -> list[str]:
    """`services`에 든 PinVi API와 웹의 설정 문제. 변수 이름만 싣고 값은 싣지 않는다."""

    found: list[str] = []
    for name in {PINVI_API, PINVI_WEB} & set(services):
        environment = ((document.get("services") or {}).get(name) or {}).get("environment") or {}
        if not isinstance(environment, Mapping):
            environment = dict(str(item).partition("=")[::2] for item in environment)
        # 렌더는 값 속 `$`를 `$$`로 적는다.
        values = {key: str(environment.get(key) or "").replace("$$", "$").strip()
                  for key in (PROXY_SECRET_ENV, SESSION_SECRET_ENV, HOPS_ENV, ORIGINS_ENV)}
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
    return sorted(set(found))
