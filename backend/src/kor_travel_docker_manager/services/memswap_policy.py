"""ADR-58 결정 8 ⅳ — 메모리 상한이 있는 서비스는 `memswap_limit = mem_limit + 1 MiB`.

`memswap_limit == mem_limit`(swap 0)는 systemd cgroup driver에서 swap을 끄지 못한다. runc가 swap 0을 "설정 안 함"으로
보고 scope 속성 `MemorySwapMax`를 `infinity`로 남기므로, cgroup 파일에 직접 쓴 `memory.swap.max=0`이 systemd가 unit
속성을 다시 적용할 때(`daemon-reload` 등) `max`로 돌아간다(2026-12-12 odroid 일회용 컨테이너 재현,
`docs/memswap-systemd.md`). 1 MiB는 0이 아니라서 `MemorySwapMax=1M`으로 실리고 재적용에도 남는다.

compose 보간은 더하기를 못 해서 호스트별 상한은 `KTDM_*_MEM_LIMIT`·`KTDM_*_MEMSWAP_LIMIT` 두 변수다. 둘이 어긋난 `.env`를
놓치지 않도록 Manager가 렌더한(보간이 끝난) 문서에서 이 관계를 검사한다.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Final

MEMSWAP_HEADROOM_BYTES: Final = 1024 * 1024

_UNITS: Final = {"": 1, "b": 1, "k": 1024, "m": 1024**2, "g": 1024**3, "t": 1024**4}
_SIZE: Final = re.compile(r"(?P<number>[0-9]+)\s*(?P<unit>[kmgt]?)b?", re.IGNORECASE)


def parse_memory_bytes(value: Any) -> int | None:
    """compose 크기(`1536m`, `"3221225472"`, `0`)를 바이트로. 읽을 수 없으면 None."""

    if value is None:
        return 0
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if text in {"", "0"}:
        return 0
    if text == "-1":
        return -1
    match = _SIZE.fullmatch(text)
    if match is None:
        return None
    return int(match["number"]) * _UNITS[match["unit"].lower()]


def _deploy_memory_limit(service: Mapping[str, Any]) -> Any:
    deploy = service.get("deploy")
    resources = deploy.get("resources") if isinstance(deploy, Mapping) else None
    limits = resources.get("limits") if isinstance(resources, Mapping) else None
    return limits.get("memory") if isinstance(limits, Mapping) else None


def memswap_violations(services: Mapping[str, Any]) -> list[str]:
    """규칙을 어긴 서비스 이름(정렬). 상한 없음은 memswap도 없어야 하고, 상한이 있으면 memswap = 상한 + 1 MiB.

    `deploy.resources.limits.memory`는 거부한다 — 그 문법에는 memswap 짝이 없어 Docker 기본(상한 2배)이 되고, `mem_limit`와
    함께 쓰면 어느 값이 이기는지 compose 버전에 달린다. 상한은 `mem_limit` 한 자리로만 쓴다.
    """

    bad: list[str] = []
    for name, service in services.items():
        if not isinstance(service, Mapping):
            continue
        if parse_memory_bytes(_deploy_memory_limit(service)) != 0:
            bad.append(str(name))
            continue
        memory = parse_memory_bytes(service.get("mem_limit"))
        swap = parse_memory_bytes(service.get("memswap_limit"))
        if memory is None or swap is None:
            bad.append(str(name))
        elif memory <= 0:
            if swap != 0:
                bad.append(str(name))
        elif swap != memory + MEMSWAP_HEADROOM_BYTES:
            bad.append(str(name))
    return sorted(bad)
