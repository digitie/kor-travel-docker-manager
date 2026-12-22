"""통합 시험이 남긴 격리 compose 프로젝트 잔재 회수.

docker 통합 시험(`ktdm-<kind>-<pid>-<suffix>` 프로젝트)은 fixture `finally`에서 `compose down --volumes`로 치운다. 그러나
pytest가 SIGKILL·외부 timeout으로 죽으면 `finally`가 돌지 않아 컨테이너(공용 PG 대역은 PGDATA 익명 볼륨까지)가 남는다 —
n150에 12일째 Up인 `ktdm-dagsterplane-4186004-*`가 그렇게 남았다(2026-10-16).

그래서 각 fixture가 **자기 프로젝트를 만들기 전에** 같은 접두사의 **죽은 실행**이 남긴 것을 회수한다. 실행은 `stamp_run`으로
서비스와 기본 네트워크에 `RUN_LABEL`(`시작 시각|pid namespace|pid`)을 남기고, 아래를 **모두** 만족할 때만 지운다.

- 시작한 지 `MIN_AGE_SECONDS`(6시간)가 지났다.
- 표시의 pid namespace가 지금 프로세스와 같고(= pid로 생사를 볼 수 있고) 그 pid가 `/proc`에 없다.

볼 수 없으면 지우지 않는다. 표시가 없는 것(이 규칙 이전의 잔재)과 다른 namespace의 6시간 넘은 것은 이름만 경고로 알린다 — 사람이
확인하고 지운다. 예전에는 이름의 pid가 `/proc`에 없다는 것만 보았는데, `--pid host` 없이 컨테이너에서 돌린 시험과 호스트의 시험이
서로를 죽은 실행으로 보고 진행 중인 컨테이너를 지웠다(2026-12-23).

대상은 compose 프로젝트 label이 그 접두사로 시작하는 컨테이너·네트워크·볼륨과 그 실행이 만든 `<project>:it` 이미지뿐이다(운영
컨테이너는 이 label을 갖지 않는다). `/proc`이 없는 호스트에서는 아무것도 하지 않는다.
"""

from __future__ import annotations

import os
import subprocess
import time
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

Runner = Callable[..., "subprocess.CompletedProcess[str]"]

_LABEL = "com.docker.compose.project"
RUN_LABEL = "ktdm.test-run"
MIN_AGE_SECONDS = 6 * 60 * 60
_KINDS = (
    (("ps", "--all", "--quiet"), ("rm", "--force", "--volumes")),
    (("network", "ls", "--quiet"), ("network", "rm")),
    (("volume", "ls", "--quiet"), ("volume", "rm", "--force")),
)


def _docker(run: Runner, *arguments: str) -> subprocess.CompletedProcess[str]:
    """시간 초과는 경고만 남기고 빈 결과로 넘어간다 — 정리 실패가 fixture를 에러로 만들지 않는다."""
    try:
        return run(["docker", *arguments], capture_output=True, text=True, check=False, timeout=120)
    except subprocess.TimeoutExpired:
        warnings.warn(f"docker {' '.join(arguments[:2])} timed out while sweeping test residue", stacklevel=2)
        return subprocess.CompletedProcess(["docker", *arguments], 124, stdout="", stderr="")


def _local_daemon() -> bool:
    """pid를 이 호스트의 `/proc`로 판정하므로 데몬도 이 호스트의 것이어야 한다 — `DOCKER_HOST`가 원격(로컬 unix 소켓이
    아닌 것)이거나 기본이 아닌 docker context면 건너뛴다(다른 호스트·컨테이너의 실행을 지우지 않게)."""
    host = os.environ.get("DOCKER_HOST", "").strip()
    if host and not host.startswith("unix://"):
        return False
    context = os.environ.get("DOCKER_CONTEXT", "").strip()
    return context in {"", "default"}


def _pid_namespace(proc: Path) -> str:
    return os.readlink(proc / "self" / "ns" / "pid")


def stamp_run(document: dict[str, Any], *, proc: Path = Path("/proc")) -> dict[str, Any]:
    """compose 문서의 서비스와 기본 네트워크에 이 실행의 표시를 남긴다(제자리 수정 후 그대로 돌려준다)."""
    try:
        namespace = _pid_namespace(proc)
    except OSError:  # `/proc`이 없으면 생사를 볼 수 없는 실행으로 남긴다 — 아무도 지우지 않는다.
        namespace = "unknown"
    stamp = f"{int(time.time())}|{namespace}|{os.getpid()}"
    networks = document.setdefault("networks", {})
    networks["default"] = networks.get("default") or {}
    for entry in (*document["services"].values(), networks["default"]):
        entry["labels"] = {**(entry.get("labels") or {}), RUN_LABEL: stamp}
    return document


def _projects(run: Runner) -> dict[str, set[str]]:
    """compose 프로젝트 → 그 자원에 남은 실행 표시들(표시가 없으면 빈 집합)."""
    found: dict[str, set[str]] = {}
    template = f'{{{{.Label "{_LABEL}"}}}}\t{{{{.Label "{RUN_LABEL}"}}}}'
    for listing in (("ps", "--all"), ("network", "ls"), ("volume", "ls")):
        listed = _docker(run, *listing, "--format", template)
        if listed.returncode != 0:
            continue
        for line in listed.stdout.splitlines():
            project, _, stamp = line.partition("\t")
            if project.strip():
                stamps = found.setdefault(project.strip(), set())
                if stamp.strip():
                    stamps.add(stamp.strip())
    return found


def _verdict(stamps: set[str], *, namespace: str, now: float, proc: Path) -> str:
    """`dead`(지운다)·`keep`(진행 중이거나 아직 이르다)·`unknown`(생사를 볼 수 없다)."""
    if len(stamps) != 1:
        return "unknown"
    started, _, rest = next(iter(stamps)).partition("|")
    owner, _, pid = rest.partition("|")
    if not all(part.isascii() and part.isdigit() for part in (started, pid)):
        return "unknown"
    if now - int(started) < MIN_AGE_SECONDS:
        return "keep"
    if owner != namespace:
        return "unknown"
    return "keep" if (proc / pid).exists() else "dead"


def sweep_dead_runs(
    prefix: str, *, run: Runner = subprocess.run, proc: Path = Path("/proc"), now: float | None = None
) -> list[str]:
    """`prefix`로 시작하는 프로젝트 중 죽은 것이 확실한 것을 지우고 그 이름들을 돌려준다(시험 시작 전 정리용)."""
    if not _local_daemon():
        return []
    try:
        namespace = _pid_namespace(proc)
    except OSError:
        return []
    moment = time.time() if now is None else now
    removed: list[str] = []
    unknown: list[str] = []
    for project, stamps in sorted(_projects(run).items()):
        if not project.startswith(prefix):
            continue
        verdict = _verdict(stamps, namespace=namespace, now=moment, proc=proc)
        if verdict == "unknown":
            unknown.append(project)
        if verdict != "dead":
            continue
        label = f"label={_LABEL}={project}"
        for listing, removal in _KINDS:
            ids = _docker(run, *listing, "--filter", label).stdout.split()
            if ids:
                _docker(run, *removal, *ids)
        _docker(run, "image", "rm", "--force", f"{project}:it")
        removed.append(project)
    if unknown:
        warnings.warn(f"생사를 확인할 수 없어 남긴 시험 프로젝트: {', '.join(unknown)}", stacklevel=2)
    return removed
