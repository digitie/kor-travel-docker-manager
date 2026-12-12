#!/usr/bin/env python3
"""H1 healthcheck 이미지 능력 사전 점검(수동 실행용 얇은 CLI).

    docker compose --env-file <env> config --format json | python3 scripts/h1-image-capability-preflight.py [서비스...]

판정은 `backend/src/kor_travel_docker_manager/services/h1_preflight.py` 하나다 — Manager의 compose mutation
경계(`ComposeService._run_unlocked`, `service_release_compose._run_mutation`)가 같은 함수로 **강제**하고, 이 CLI는
호스트 compose(odroid `/opt/kor-travel-odroid/compose.yml` 등 Manager 밖 렌더)를 손으로 바꾸기 전에 같은 판정을
보려고 둔다. 표준 라이브러리만 쓰므로 backend를 설치하지 않은 호스트에서도 돈다. 모자라면 1, 모르는 서비스는 2.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_MODULE = (
    Path(__file__).resolve().parents[1]
    / "backend" / "src" / "kor_travel_docker_manager" / "services" / "h1_preflight.py"
)
_SPEC = importlib.util.spec_from_file_location("ktdm_h1_preflight", _MODULE)
assert _SPEC and _SPEC.loader
h1_preflight = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = h1_preflight
_SPEC.loader.exec_module(h1_preflight)


def main(argv: list[str]) -> int:
    code, summary, errors = h1_preflight.main(argv, sys.stdin.read())
    for line in errors:
        print(line, file=sys.stderr)
    if summary:
        print(summary)
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
