"""H1 healthcheck 이미지 능력 사전 점검 — 고정 렌더의 새 healthcheck·명령을 그 이미지가 실행할 수 있는가.

H1은 healthcheck을 (A) curl exec, (B) Common heartbeat 래퍼 + 파일 신선도로 바꾼다. 둘 다 **이미지에 그 능력이
있어야** 한다 — curl 없는 옛 이미지에 (A)가 붙으면 healthy 서비스가 unhealthy가 되고, heartbeat 모듈 없는 옛
이미지에 (B)가 붙으면 code-server가 아예 뜨지 않는다(Map은 entrypoint 봉인이 새 argv를 거부한다).

이 모듈은 Manager가 compose를 **바꾸는** 두 낮은 경계에서 불린다 — `ComposeService._run_unlocked`(ensure·
pinned rebuild·converge·rotate 등 frozen 단일 파일 렌더를 stdin으로 넘기는 모든 mutation)와
`service_release_compose._run_mutation`(release candidate·current recreate의 `-f -` stdin 렌더). 둘 다 compose에
실제로 넘길 **바로 그 문서**(이미지가 sha256 ID로 고정된 경우 포함)를 본다. 모자라면 `H1PreflightError`로
mutation 전에 멈춘다(fail-closed, 건너뛰기 스위치 없음).

점검은 읽기 전용이다 — `docker image inspect`와 `docker run --rm --network none --user 0 --entrypoint …` 일회성
컨테이너. 결과는 이미지 ID 단위로 프로세스 안에 캐시한다(같은 ID의 내용은 바뀌지 않는다).

수동 실행: ``docker compose config --format json | python3 scripts/h1-image-capability-preflight.py [서비스...]``.
"""

from __future__ import annotations

import json
import posixpath
import shlex
import subprocess
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from kor_travel_docker_manager.services.errors import DeploymentContractError

HEARTBEAT_MODULE = "kortravelcommon.heartbeat"

#: 능력 이름. ``curl-or-node``는 pinvi-web 전환형 healthcheck(curl 있으면 curl, 없으면 Node fetch)이다.
CURL = "curl"
CURL_OR_NODE = "curl-or-node"
SHELL = "shell"
HEARTBEAT = "heartbeat"
HEARTBEAT_ESCALATION = "heartbeat-escalation"
HEARTBEAT_ENTRYPOINT = "heartbeat-entrypoint"

#: entrypoint 안에서 argv를 그대로 넘기는 것으로 보는 실행 파일(init·셸 자체). 그 밖의 절대 경로 스크립트는
#: heartbeat 래퍼 모양을 알아야 한다 — Map `dagster-entrypoint.sh`처럼 production argv를 봉인한 스크립트는
#: 모르는 모양을 거부한다.
#: entrypoint 스크립트가 heartbeat 래퍼를 알거나(모듈 이름이 있다) argv를 봉인하지 않으면(봉인 거부 문구가 없다) 0.
_SEALED_ENTRYPOINT_PROBE = 'grep -q -F "$1" "$2" || ! grep -q -i -E "sealed|launch contract" "$2"'
_PASS_THROUGH_ENTRYPOINTS = frozenset({"tini", "docker-init", "dumb-init", "env", "sh", "bash", "dash"})

_DOCKER_OPTIONS_WITH_VALUE = frozenset({"-H", "--host", "-c", "--context", "--config", "-l", "--log-level"})
_GLOBAL_OPTIONS_WITH_VALUE = frozenset({
    "-p", "--project-name", "--project-directory", "--env-file", "-f", "--file", "--profile",
    "--ansi", "--progress", "--parallel",
})
_UP_OPTIONS_WITH_VALUE = frozenset({
    "--wait-timeout", "-t", "--timeout", "--scale", "--pull", "--exit-code-from", "--attach",
    "--no-attach",
})
_RUN_OPTIONS_WITH_VALUE = frozenset({
    "--name", "-e", "--env", "--env-from-file", "--entrypoint", "-u", "--user", "-w", "--workdir",
    "-v", "--volume", "-p", "--publish", "-l", "--label", "--pull", "--cap-add", "--cap-drop",
})
#: 컨테이너를 (다시) 만드는 명령 — 그때 렌더의 healthcheck·command가 새 컨테이너에 박힌다.
_CREATING_ACTIONS = frozenset({"up", "create", "run"})

Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


class H1PreflightError(ValueError):
    """렌더가 요구하는 H1 능력이 이미지에 없다(또는 이미지가 없다)."""


@dataclass(frozen=True)
class Need:
    capability: str
    #: heartbeat 계열: 이미지 안에서 부를 인터프리터(명령에 적힌 그대로 — ``python``·``/usr/local/bin/python``).
    interpreter: str = "python"
    #: ``--probe module:factory``의 값(있으면 import·getattr까지 확인).
    probe: str | None = None


def _words(value: Any) -> list[str]:
    if isinstance(value, str):
        try:
            return shlex.split(value)
        except ValueError:
            return value.split()
    if isinstance(value, Sequence):
        return [str(word) for word in value]
    return []


def _base(word: str) -> str:
    return posixpath.basename(word)


def _is_python(word: str) -> bool:
    base = _base(word)
    return base == "python" or (base.startswith("python") and base[6:].replace(".", "").isdigit())


def _heartbeat_invocations(words: Sequence[str]) -> list[tuple[str, int]]:
    """``<python> [인터프리터 플래그…] -m kortravelcommon.heartbeat``마다 (인터프리터, -m 위치)."""
    found = []
    for index, word in enumerate(words):
        if not _is_python(word):
            continue
        cursor = index + 1
        while cursor < len(words) and words[cursor].startswith("-") and words[cursor] != "-m":
            cursor += 1
        if words[cursor:cursor + 2] == ["-m", HEARTBEAT_MODULE]:
            found.append((word, cursor))
    return found


def _probe_spec(words: Sequence[str], start: int) -> str | None:
    for index in range(start, len(words) - 1):
        if words[index] == "--":
            return None
        if words[index] == "--probe":
            return words[index + 1]
    return None


def service_needs(service: Mapping[str, Any]) -> frozenset[Need]:
    """렌더된 서비스 하나가 이미지에 요구하는 H1 능력."""
    needs: set[Need] = set()
    healthcheck = service.get("healthcheck") or {}
    test = healthcheck.get("test") if isinstance(healthcheck, Mapping) else None
    if isinstance(healthcheck, Mapping) and healthcheck.get("disable"):
        test = None
    if isinstance(test, str):
        test = ["CMD-SHELL", test]
    if isinstance(test, Sequence) and test:
        kind = str(test[0])
        if kind == "CMD":
            words = [str(word) for word in test[1:]]
            if words and _base(words[0]) == "curl":
                needs.add(Need(CURL))
        elif kind == "CMD-SHELL":
            needs.add(Need(SHELL))
            script = " ".join(str(word) for word in test[1:])
            words = _words(script)
            if "command -v curl" in script and any(_base(word) == "node" for word in words):
                needs.add(Need(CURL_OR_NODE))
            elif any(_base(word) == "curl" for word in words):
                needs.add(Need(CURL))
        else:
            words = []
        for interpreter, position in _heartbeat_invocations(words):
            capability = HEARTBEAT_ESCALATION if any(
                word.startswith("--escalate") for word in words[position:]
            ) else HEARTBEAT
            needs.add(Need(capability, interpreter=interpreter))
    command = _words(service.get("command"))
    entrypoint = _words(service.get("entrypoint"))
    for words in (command, [*entrypoint, *command]):
        for interpreter, position in _heartbeat_invocations(words):
            needs.add(Need(HEARTBEAT, interpreter=interpreter, probe=_probe_spec(words, position)))
            needs.add(Need(HEARTBEAT_ENTRYPOINT))
    return frozenset(needs)


def _depends_on(service: Mapping[str, Any]) -> list[str]:
    value = service.get("depends_on") or []
    if isinstance(value, Mapping):
        return [str(name) for name in value]
    return [str(name) for name in value] if isinstance(value, Sequence) and not isinstance(value, str) else []


def _closure(services: Mapping[str, Any], names: Iterable[str]) -> set[str]:
    seen: set[str] = set()
    pending = list(names)
    while pending:
        name = pending.pop()
        if name in seen or name not in services:
            continue
        seen.add(name)
        pending.extend(_depends_on(services[name] or {}))
    return seen


def creating_services(args: Sequence[str], document: Mapping[str, Any]) -> list[str] | None:
    """compose 인자(``compose`` 뒤)가 컨테이너를 만드는 명령이면 영향받는 서비스, 아니면 ``None``.

    서비스를 명시하지 않은 ``up``·``create``는 렌더의 모든 서비스다. ``--no-deps``가 없으면 ``depends_on`` 닫힘을
    더한다(compose가 그것도 만들거나 다시 만든다).
    """
    services = document.get("services") if isinstance(document, Mapping) else None
    if not isinstance(services, Mapping):
        return None
    index = 0
    while index < len(args):
        word = args[index]
        if word in _GLOBAL_OPTIONS_WITH_VALUE:
            index += 2
            continue
        if word.startswith("-"):
            index += 1
            continue
        break
    if index >= len(args) or args[index] not in _CREATING_ACTIONS:
        return None
    action = args[index]
    with_value = _RUN_OPTIONS_WITH_VALUE if action == "run" else _UP_OPTIONS_WITH_VALUE
    named: list[str] = []
    flags: set[str] = set()
    cursor = index + 1
    while cursor < len(args):
        word = args[cursor]
        if word == "--":
            cursor += 1
            continue
        if word.startswith("-"):
            flags.add(word.split("=", 1)[0])
            cursor += 2 if word in with_value else 1
            continue
        named.append(word)
        if action == "run":
            break  # 그 뒤는 컨테이너 argv다.
        cursor += 1
    if not named:
        if action == "run":
            return None
        named = list(services)
    selected = set(named) & set(services)
    if "--no-deps" not in flags:
        selected = _closure(services, selected)
    return sorted(selected)


def _default_runner(argv: Sequence[str], *, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(argv), capture_output=True, text=True, timeout=180, check=False,
        env=dict(env) if env is not None else None,
    )


_CACHE: dict[tuple[str, str, str], tuple[bool, str]] = {}
#: 나눈 PinVi 관리 웹의 `container_name`. compose와 같은지는 `test_pinvi_admin_web_split.py`가 본다.
_PINVI_ADMIN_CONTAINER = "pinvi-admin-web-latest"


class _Transient(Exception):
    """docker 호출 자체가 실패했다(시간 초과·실행 불가). 능력 부재와 구별하고 캐시하지 않는다(재리뷰 P2-b)."""


class Preflight:
    """이미지 능력 점검기. ``docker``는 ``["docker"]`` 또는 ``["docker", "--host", H]``(호출자의 대상 daemon)."""

    def __init__(
        self,
        *,
        docker: Sequence[str] = ("docker",),
        runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
        env: Mapping[str, str] | None = None,
        cache: dict[tuple[str, str, str], tuple[bool, str]] | None = None,
    ) -> None:
        self._docker = list(docker)
        self._runner = runner or _default_runner
        self._env = env
        self._cache = _CACHE if cache is None else cache
        self._images: dict[str, Mapping[str, Any] | None] = {}

    def _run(self, argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        return self._runner([*self._docker, *argv], env=self._env)

    def _inspect(self, image: str) -> Mapping[str, Any] | None:
        if image not in self._images:
            try:
                completed = self._run(["image", "inspect", "--format", "{{json .}}", image])
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise _Transient(f"docker image inspect 실패({type(exc).__name__})") from exc
            parsed = None
            if completed is not None and completed.returncode == 0:
                try:
                    value = json.loads(completed.stdout)
                    parsed = value if isinstance(value, Mapping) else None
                except ValueError:
                    parsed = None
            elif completed is not None and (said := str(completed.stderr or "").lower()) and "no such image" not in said:
                raise _Transient(f"docker image inspect 실패(종료 코드 {completed.returncode})")
            self._images[image] = parsed
        return self._images[image]

    def container_running(self, name: str) -> bool:
        """이름이 정확히 같은 컨테이너가 돌고 있는가. 읽지 못하면 없다고 보지 않고 멈춘다."""

        try:
            completed = self._run(["container", "ls", "--filter", f"name={name}", "--format", "{{.Names}}"])
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise H1PreflightError(f"docker container ls 실패({type(exc).__name__})") from exc
        if completed.returncode:
            raise H1PreflightError(f"docker container ls 실패(종료 코드 {completed.returncode})")
        return name in str(completed.stdout or "").split()

    def _probe(self, image_id: str, argv: Sequence[str]) -> bool:
        try:
            completed = self._run(
                ["run", "--rm", "--network", "none", "--user", "0", "--pull", "never", *argv[:2],
                 image_id, *argv[2:]]
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise _Transient(f"docker run 점검 실패({type(exc).__name__})") from exc
        return completed.returncode == 0

    def _python_check(self, image_id: str, interpreter: str, code: str) -> bool:
        return self._probe(image_id, ["--entrypoint", interpreter, "-I", "-c", code])

    def _check(self, image_id: str, config: Mapping[str, Any], entrypoint: list[str] | None,
               need: Need) -> tuple[bool, str]:
        capability = need.capability
        if capability == CURL:
            return self._probe(image_id, ["--entrypoint", "curl", "--version"]), "curl이 없다"
        if capability == CURL_OR_NODE:
            ok = (self._probe(image_id, ["--entrypoint", "curl", "--version"])
                  or self._probe(image_id, ["--entrypoint", "node", "--version"]))
            return ok, "curl도 node도 없다"
        if capability == SHELL:
            return self._probe(image_id, ["--entrypoint", "sh", "-c", "true"]), "CMD-SHELL용 sh가 없다"
        if capability in {HEARTBEAT, HEARTBEAT_ESCALATION}:
            lines = [f"import {HEARTBEAT_MODULE} as h", "assert hasattr(h, 'check_heartbeat')"]
            if capability == HEARTBEAT_ESCALATION:
                # py 0.1.0.dev7: 앞 컨테이너 실행이 남긴 파일로 새 writer를 죽이지 않는다(재시작 고리 수정).
                lines += ["import inspect",
                          "assert 'pid1_started' in inspect.signature(h.check_heartbeat).parameters"]
            if need.probe:
                module, _, attribute = need.probe.partition(":")
                lines += ["import importlib", f"getattr(importlib.import_module({module!r}), {attribute!r})"]
            ok = self._python_check(image_id, need.interpreter, "; ".join(lines))
            what = (f"{need.interpreter}로 {HEARTBEAT_MODULE}"
                    + (" (py 0.1.0.dev7 이상 — escalation 재시작 고리 수정)" if capability == HEARTBEAT_ESCALATION
                       else "") + (f"·probe {need.probe}" if need.probe else "") + "를 import할 수 없다")
            return ok, what
        if capability == HEARTBEAT_ENTRYPOINT:
            effective = entrypoint if entrypoint is not None else _words(config.get("Entrypoint"))
            scripts = [word for word in effective
                       if word.startswith("/") and _base(word) not in _PASS_THROUGH_ENTRYPOINTS]
            for script in scripts:
                # argv를 **봉인하는** entrypoint(지금은 Map `dagster-entrypoint.sh` — 거부 문구에 "sealed launch
                # contract")만 heartbeat 래퍼 모양을 알아야 한다. Geo `ktg-dagster-entrypoint`·Transport
                # `/entrypoint.sh`처럼 끝에서 `exec "$@"`로 그대로 넘기는 스크립트는 통과다(H1 리뷰 후속 — 그런
                # 스크립트를 막으면 #687의 Geo code server 배포가 거짓 양성으로 멈춘다).
                if not self._probe(image_id, ["--entrypoint", "sh", "-c", _SEALED_ENTRYPOINT_PROBE, "sh",
                                              HEARTBEAT_MODULE, script]):
                    return False, (f"entrypoint {script}가 heartbeat 래퍼 명령을 모른다(봉인된 argv가 거부할 수 있다 — "
                                   "그 프로젝트의 H1 heartbeat 이미지를 먼저 배포한다)")
            return True, ""
        return False, f"모르는 능력 {capability}"

    def missing(
        self,
        document: Mapping[str, Any],
        services: Iterable[str] | None = None,
        *,
        may_build: bool = False,
        rebuilding: bool = False,
    ) -> list[str]:
        """모자란 점검을 사람이 읽을 문장으로. 비면 통과.

        ``may_build``: 이 compose 명령이 없는 이미지를 ``build:``로 만들 수 있다(``--no-build`` 없음). 그때 아직
        없는 이미지는 확인할 수 없으므로 건너뛴다 — 고정 배포 경로는 모두 ``--no-build``·미리 만든 이미지다.

        ``rebuilding``: 명령이 ``--build``라 ``build:``가 있는 서비스는 이 호출에서 **새로** 만든다 — 같은 tag의 옛 로컬
        이미지를 보면 엉뚱한 판정이 되므로 그 서비스는 건너뛴다(재리뷰 P2-a; 빌드 뒤 확인은 하지 않는다 — 고정 배포
        경로는 ``--build``를 쓰지 않는다).

        docker 호출 자체가 실패하면(시간 초과·실행 불가) "능력 없음"이 아니라 그 사실로 보고하고 캐시하지 않는다.
        """
        rendered = document.get("services") if isinstance(document, Mapping) else None
        if not isinstance(rendered, Mapping):
            return ["렌더된 compose에 services가 없다"]
        problems: list[str] = []
        for name in sorted(rendered if services is None else services):
            service = rendered.get(name)
            if not isinstance(service, Mapping):
                problems.append(f"{name}: 렌더에 없는 서비스")
                continue
            needs = service_needs(service)
            if not needs:
                continue
            image = service.get("image")
            if not isinstance(image, str) or not image:
                problems.append(f"{name}: 이미지가 지정되지 않았다(H1 능력 {sorted(n.capability for n in needs)})")
                continue
            if rebuilding and service.get("build"):
                continue
            try:
                inspected = self._inspect(image)
            except _Transient as exc:
                problems.append(f"{name}: 이미지 {image} 점검 중 docker 오류 — {exc}(능력 판정 못 함, 다시 시도한다)")
                continue
            if inspected is None and may_build and service.get("build"):
                continue
            if inspected is None:
                problems.append(f"{name}: 이미지 {image}를 찾을 수 없다(로컬에 없음·pull 안 됨) — "
                                "H1 능력을 확인하기 전에 이미지를 먼저 준비한다")
                continue
            image_id = str(inspected.get("Id") or image)
            config = inspected.get("Config") or {}
            override = service.get("entrypoint")
            entrypoint = _words(override) if override is not None else None
            for need in sorted(needs, key=lambda item: (item.capability, item.interpreter, item.probe or "")):
                key = (image_id, need.capability,
                       f"{need.interpreter}|{need.probe}|{' '.join(entrypoint or [])}")
                if key not in self._cache:
                    try:
                        self._cache[key] = self._check(image_id, config, entrypoint, need)
                    except _Transient as exc:
                        problems.append(f"{name}: 이미지 {image} 점검 중 docker 오류 — {exc}(능력 판정 못 함, "
                                        "다시 시도한다)")
                        continue
                ok, reason = self._cache[key]
                if not ok:
                    problems.append(f"{name}: 이미지 {image}에 {reason}")
        return problems


def docker_prefix(command: Sequence[str]) -> tuple[list[str], list[str]] | None:
    """``docker [--host H] compose …`` argv를 (docker 접두, compose 뒤 인자)로. compose 명령이 아니면 ``None``."""
    words = [str(word) for word in command]
    if not words or _base(words[0]) != "docker":
        return None
    index = 1
    while index < len(words) and words[index] != "compose":
        if words[index] in _DOCKER_OPTIONS_WITH_VALUE:
            index += 2
        elif words[index].startswith("-"):
            index += 1
        else:
            return None  # `docker exec …` 등 — compose 명령이 아니다.
    if index >= len(words):
        return None
    return words[:index], words[index + 1:]


def _has_flag(args: Sequence[str], flag: str) -> bool:
    return any(word == flag or word.startswith(flag + "=") for word in args)


def assert_render_capabilities(
    command: Sequence[str],
    render: Mapping[str, Any] | str | None,
    *,
    env: Mapping[str, str] | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> list[str]:
    """compose mutation argv와 stdin 렌더를 받아, 만들 컨테이너의 H1 능력을 확인한다.

    컨테이너를 만들지 않는 명령이면 아무것도 하지 않는다. 모자라면 ``H1PreflightError``. 돌려주는 값은 점검한
    서비스 이름(시험·로그용)이다.
    """
    split = docker_prefix(command)
    if split is None or render is None:
        return []
    docker, args = split
    document: Any = render
    if isinstance(render, str):
        try:
            document = json.loads(render)
        except ValueError:
            import yaml  # backend 의존성. stdin 렌더가 YAML인 경로(현재 없음)도 판정한다.

            document = yaml.safe_load(render)
    if not isinstance(document, Mapping):
        if creating_services(args, {"services": {}}) is not None:
            raise H1PreflightError("H1 이미지 능력 사전 점검: compose 렌더를 읽을 수 없다")
        return []
    services = creating_services(args, document)
    if not services:
        return []
    # Map code-server를 만들 때만 그 수집 설정을, PinVi를 만들 때만 그 앞단 주소, 토큰 키, 관리자 로그인 설정을 본다.
    # 다른 서비스를 만드는 명령은 값이 없어도 지나간다.
    from kor_travel_docker_manager.services import (
        map_theme_attach,
        pinvi_admin_login,
        pinvi_front_address,
        pinvi_token_secrets,
    )

    problems = map_theme_attach.problems(document, services)
    if problems:
        raise H1PreflightError(
            "Map 수집 설정 점검 실패 — compose를 바꾸기 전에 멈춘다(root `.env`): " + "; ".join(problems)
        )
    problems = pinvi_front_address.problems(document, services)
    if problems:
        raise H1PreflightError(
            "PinVi 앞단 주소 점검 실패 — compose를 바꾸기 전에 멈춘다(root `.env`): " + "; ".join(problems)
        )
    problems = pinvi_token_secrets.problems(document, services)
    if problems:
        raise H1PreflightError(
            "PinVi 토큰 키 점검 실패 — compose를 바꾸기 전에 멈춘다(root `.env`): " + "; ".join(problems)
        )
    preflight = Preflight(docker=docker, runner=runner, env=env)
    problems = pinvi_admin_login.problems(document, services) or pinvi_admin_login.pairing_problems(
        document, services, lambda: preflight.container_running(_PINVI_ADMIN_CONTAINER)
    )
    if problems:
        raise H1PreflightError(
            "PinVi 관리자 로그인 설정 점검 실패 — compose를 바꾸기 전에 멈춘다(root `.env`): " + "; ".join(problems)
        )
    may_build, rebuilding = "--no-build" not in args, _has_flag(args, "--build")
    problems = preflight.missing(
        document, services, may_build=may_build, rebuilding=rebuilding
    )
    if problems:
        raise H1PreflightError(
            "H1 이미지 능력 사전 점검 실패 — compose를 바꾸기 전에 멈춘다: " + "; ".join(problems)
        )
    # 앱의 code-server나 공용 plane을 만들 때만 두 쪽의 Dagster 버전을 비교한다.
    from kor_travel_docker_manager.services import dagster_app_versions

    try:
        problems = dagster_app_versions.problems(
            document, services, reader=dagster_app_versions.Reader(docker, env=env, runner=runner),
            may_build=may_build, rebuilding=rebuilding,
        )
    except DeploymentContractError as exc:
        problems = [str(exc)]
    if problems:
        raise H1PreflightError("Dagster 버전 점검 실패 — compose를 바꾸기 전에 멈춘다: " + "; ".join(problems))
    # 관리 화면의 비밀번호 저장소도 같은 문서·같은 자리에서 본다. Manager의 모든 compose 변경이 여기를 지난다.
    from kor_travel_docker_manager.services import ui_password_store

    project = next((args[index + 1] for index, word in enumerate(args[:-1]) if word in {"-p", "--project-name"}), None)
    custom = None if runner is None else (lambda argv, *, env=None, input=None: runner(argv, env=env))
    target = ui_password_store.Docker(docker, env=env, **({"runner": custom} if custom else {}))
    problems = ui_password_store.problems(document, services, docker=target, project=project)
    if problems:
        raise H1PreflightError(
            "관리 화면 비밀번호 저장소 점검 실패 — compose를 바꾸기 전에 멈춘다(docs/ui-password.md): " + "; ".join(problems)
        )
    return services


def main(argv: Sequence[str], stdin_text: str) -> tuple[int, str, list[str]]:
    """CLI 본체: (종료 코드, 표준 출력 한 줄, 표준 오류 줄들)."""
    argv = list(argv)
    may_build = "--may-build" in argv
    argv = [word for word in argv if word != "--may-build"]
    document = json.loads(stdin_text)
    rendered = document.get("services") or {}
    wanted = list(argv) or sorted(rendered)
    unknown = [name for name in wanted if name not in rendered]
    if unknown:
        return 2, "", [f"unknown service: {name}" for name in unknown]
    preflight = Preflight(cache={})
    problems = preflight.missing(document, wanted, may_build=may_build)
    errors = [f"H1 preflight FAIL {line}" for line in problems]
    return (1 if problems else 0), f"H1 preflight: {len(wanted)} services, {len(problems)} missing", errors
