#!/usr/bin/env python3
"""H1 healthcheck 이미지 능력 사전 점검 — 렌더된 compose의 새 healthcheck을 이미지가 실행할 수 있는가.

H1은 healthcheck을 (A) curl exec, (B) Common heartbeat 래퍼 + 파일 신선도로 바꾼다. 둘 다 **이미지에 그 능력이
있어야** 한다 — curl 없는 옛 이미지에 (A)가 붙으면 healthy 서비스가 unhealthy가 되고, heartbeat 모듈 없는 옛
이미지에 (B)가 붙으면 code-server가 아예 뜨지 않는다. 그래서 `docker compose up` 전에 이 점검을 통과해야 한다.

    docker compose --env-file <env> config --format json | python3 scripts/h1-image-capability-preflight.py [서비스...]

서비스를 주지 않으면 렌더된 모든 서비스를 본다(profile로 꺼진 서비스는 compose config에 나오지 않는다). 이미지마다
`docker run --rm --network none --entrypoint ...`로 한 번 확인한다(읽기 전용 일회성 컨테이너). 모자란 서비스가
하나라도 있으면 목록을 찍고 1로 끝난다 — 그 서비스의 프로젝트 H1 이미지를 먼저 배포한다.
"""

from __future__ import annotations

import json
import subprocess
import sys

_HEARTBEAT = "kortravelcommon.heartbeat"


def _needs(service: dict) -> set[str]:
    needs = set()
    test = ((service.get("healthcheck") or {}).get("test")) or []
    if isinstance(test, list) and len(test) > 1 and test[0] == "CMD":
        if test[1].rsplit("/", 1)[-1] == "curl":
            needs.add("curl")
        if _HEARTBEAT in test:
            needs.add("heartbeat")
    command = [str(word) for word in service.get("command") or []]
    if command[1:3] == ["-m", _HEARTBEAT]:
        needs.add("heartbeat")
    return needs


def _has(image: str, need: str) -> bool:
    if need == "curl":
        argv = ["--entrypoint", "sh", image, "-c", "command -v curl >/dev/null"]
    else:
        code = (
            "import kortravelcommon.heartbeat as h, kortravelcommon.dagster_heartbeat; "
            "assert hasattr(h, 'check_heartbeat')"
        )
        argv = ["--entrypoint", "python", image, "-I", "-c", code]
    result = subprocess.run(
        ["docker", "run", "--rm", "--network", "none", "--user", "0", *argv],
        capture_output=True, text=True, timeout=120, check=False,
    )
    return result.returncode == 0


def main(argv: list[str]) -> int:
    document = json.load(sys.stdin)
    services = document.get("services") or {}
    wanted = argv or sorted(services)
    missing, checked = [], {}
    for name in wanted:
        service = services.get(name)
        if service is None:
            print(f"unknown service: {name}", file=sys.stderr)
            return 2
        image = service.get("image")
        for need in sorted(_needs(service)):
            if not image:
                missing.append(f"{name}: {need} (no image)")
                continue
            key = (image, need)
            if key not in checked:
                checked[key] = _has(image, need)
            if not checked[key]:
                missing.append(f"{name}: image {image} lacks {need}")
    for line in missing:
        print("H1 preflight FAIL", line, file=sys.stderr)
    print(f"H1 preflight: {len(checked)} image checks, {len(missing)} missing")
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
