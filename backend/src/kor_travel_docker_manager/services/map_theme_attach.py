"""Map 수집 컨테이너를 만들기 전에 문체부 목록 붙임 모드를 본다.

없거나 비면 compose 기본값 `off`다. 모르는 값은 `off`로 바꾸지 않고 멈춘다. 장소를 합친 뒤에 `off`로 적재하면 옛 목록이 내린
장소를 다시 잡으므로, 오타를 조용히 `off`로 읽으면 안 된다. 그대로 넘기면 Map이 설정을 읽다가 실패해 수집 컨테이너가 뜨지 않는다.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Final

CODE_SERVER: Final = "kor-travel-map-dagster-code-server"
MODE_ENV: Final = "KOR_TRAVEL_MAP_MCST_THEME_ATTACH_MODE"
#: Map `KorTravelMapSettings.mcst_theme_attach_mode`가 받는 값과 같다.
MODES: Final = ("off", "dry_run", "apply")


def problems(document: Mapping[str, Any], services: Iterable[str]) -> list[str]:
    """`services`에 Map code-server가 있을 때 그 렌더의 문제. 값은 싣지 않는다."""

    if CODE_SERVER not in set(services):
        return []
    service = (document.get("services") or {}).get(CODE_SERVER) or {}
    environment = service.get("environment") or {}
    if not isinstance(environment, Mapping):
        environment = dict(str(item).partition("=")[::2] for item in environment)
    # 이름이 없거나 비면 Map도 기본값 `off`로 읽는다(`env_ignore_empty`).
    value = environment.get(MODE_ENV)
    return [] if value in (None, "", *MODES) else [f"{MODE_ENV} must be one of {', '.join(MODES)}"]
