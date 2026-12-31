"""현재 release의 선택 runtime만 고정 Compose로 재생성한다.

호출자가 root와 기존 Manager 전역 잠금 G를 확보한 뒤 client·고정 plan·manifest를
전달해야 한다. 이 모듈은 잠금을 풀거나 pointer·manifest를 갱신하지 않는다.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
from copy import deepcopy
from pathlib import Path
from typing import Any

from kor_travel_docker_manager.services import h1_preflight, service_release
from kor_travel_docker_manager.services.compose_service import (
    _EXTERNAL_PROJECT_PASSTHROUGH_ENV,
    _escape_materialized_compose_environment_values,
)
from kor_travel_docker_manager.services.secret_scrub import (
    load_secret_environment,
    redact_secret_text,
)
from kor_travel_docker_manager.services.service_release import ServiceReleaseError
from kor_travel_docker_manager.services.trusted_install import GLOBAL_MUTATION_LOCK_PATH


def _environment() -> dict[str, str]:
    return {key: value for key, value in os.environ.items()
            if key in _EXTERNAL_PROJECT_PASSTHROUGH_ENV or key.startswith("DOCKER_")}


def _secrets(manifests: dict[str, dict[str, Any]]) -> list[tuple[str, str | None]]:
    result: list[tuple[str, str | None]] = []
    for manifest in manifests.values():
        for group in manifest["groups"].values():
            path = group["env_file"] or str(Path(group["working_dir"]) / ".env")
            result.extend(load_secret_environment(path))
    return result


def _resolved_secrets(resolved: dict[str, Any]) -> list[tuple[str, str | None]]:
    result: list[tuple[str, str | None]] = []
    for definition in resolved["services"].values():
        environment = definition.get("environment", {}) if isinstance(definition, dict) else {}
        if isinstance(environment, dict):
            result.extend((str(key), str(value) if value is not None else None)
                          for key, value in environment.items())
        elif isinstance(environment, list):
            for entry in environment:
                if isinstance(entry, str):
                    key, separator, value = entry.partition("=")
                    result.append((key, value if separator else None))
    return result


def _detail(text: str | bytes | None, secrets: list[tuple[str, str | None]] | None) -> str:
    if secrets is None:
        return "실패 상세를 가릴 앱 환경파일을 읽지 못했습니다"
    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="replace")
    return redact_secret_text(text or "", secrets)[:4000]


def _verify(manifests: dict[str, dict[str, Any]], client: Any, *, stopped: str | None = None,
            watch: service_release.RestartWatch | None = None) -> dict[str, Any]:
    """``watch``를 받으면 모두 정상일 때 한 번 기다렸다 다시 본다. 이미 충분히 지켜봤으면 기다리지 않는다."""
    options = {key: value for key, value in (("stopped", stopped), ("watch", watch)) if value is not None}

    def look() -> dict[str, Any]:
        return {name: service_release.verify_release_manifest(manifest, client=client, **options)
                for name, manifest in manifests.items()}

    verified = look()
    if watch is not None and not _unhealthy(verified) and watch.settle():
        verified = look()
    return verified


def _unhealthy(verified: dict[str, Any]) -> str:
    """정상이 아닌 서비스와 이유. 모두 정상이면 빈 문자열이다."""
    return "; ".join(name + ": " + "; ".join(value.get("issues", []))
                     for name, value in verified.items() if value.get("result") != "healthy")


def _mutation_lock_fd() -> int:
    """호출자가 보유한 기존 canonical G FD만 자식에게 그대로 상속한다."""
    expected = GLOBAL_MUTATION_LOCK_PATH.stat()
    matches = []
    for name in os.listdir('/proc/self/fd'):
        if not name.isdecimal():
            continue
        try:
            actual = os.fstat(int(name))
        except OSError:
            continue
        if (actual.st_dev, actual.st_ino) == (expected.st_dev, expected.st_ino):
            matches.append(int(name))
    if len(matches) != 1:
        raise ServiceReleaseError('보유한 canonical G descriptor를 하나로 확인할 수 없습니다')
    return matches[0]


def preflight_capabilities(prefix: list[str], render: Any, names: list[str], *,
                           env: dict[str, str] | None = None) -> None:
    """release 경로의 **admission**에서 H1 이미지 능력을 미리 본다(재리뷰 P1-2).

    ``_run_mutation``도 같은 판정을 하지만 그것은 컨테이너를 만드는 순간이다 — 그 전에 runtime을 멈추거나
    snapshot·backup·migration을 했다면 실패가 서비스를 내린 채로 남긴다. 그래서 각 후보 경로는 멈춤·backup·
    migration **전**(plan 모드 포함)에 같은 렌더·같은 대상 daemon으로 이것을 부른다. ``prefix``는
    ``docker [--host H] compose … -f -``, ``render``는 compose stdin에 줄 문서(문자열 또는 Mapping)다.
    """
    command = [*prefix, "up", "--no-start", "--no-deps", "--no-build", *names]
    try:
        h1_preflight.assert_render_capabilities(command, render, env=env)
    except h1_preflight.H1PreflightError as exc:
        raise ServiceReleaseError(str(exc)) from exc


def _run_mutation(command: list[str], *, additional_fds: tuple[int, ...] = (), **kwargs: Any) -> tuple[Any, list[str]]:
    """자식 종료 전 G 해제를 막고, 부모만 강제 종료돼도 자식이 G를 보유한다.

    ``docker [--host H] compose … -f - <up|create|run>``이면 먼저 H1 이미지 능력 사전 점검을 stdin 렌더(그대로
    compose에 갈 문서)로 돌린다 — release candidate·current recreate 경로가 모두 여기를 지난다. 모자라면
    ``ServiceReleaseError``로 자식을 띄우기 전에 멈춘다.
    """
    try:
        h1_preflight.assert_render_capabilities(
            command, kwargs.get("input"), env=kwargs.get("env")
        )
    except h1_preflight.H1PreflightError as exc:
        raise ServiceReleaseError(str(exc)) from exc
    interrupted: list[str] = []
    previous = {}
    def defer(signum: int, frame: Any) -> None:
        interrupted.append(signal.Signals(signum).name)
    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, defer)
    try:
        completed = subprocess.run(command, pass_fds=(_mutation_lock_fd(), *additional_fds), **kwargs)
        return completed, interrupted
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def recreate_current(plan: dict[str, Any], manifests: dict[str, dict[str, Any]], *,
                     client: Any, wait_timeout: int = 120, execute: bool = False,
                     only: str | None = None) -> dict[str, Any]:
    """root/G를 보유한 호출자 아래 config를 고정하고 선택 runtime만 다룬다. ``only``는 그 묶음의 서비스 하나로 좁힌다.

    ``only``로 고른 서비스는 멈춰 있어도 된다. 비밀번호 저장소를 복원하거나 새로 정하려면 먼저 멈춰야 하기 때문이다. 컨테이너가
    하나이고 이미지가 표식과 같아야 하며, 나머지 서비스는 모두 healthy여야 하는 것은 그대로다.

    execute=False도 현재 release 건강·resolved 이미지 ID를 검증한다. Docker 변경은
    execute=True일 때만 수행한다. mutation subprocess의 host timeout은 두지 않는다.
    CLI만 죽이고 daemon의 작업이 계속되는 동안 호출자가 G를 놓지 않도록 Compose의
    --wait-timeout만 사용한다. 실패 시 자동 rollback이나 새 release 발행은 하지 않는다.
    """
    if not isinstance(wait_timeout, int) or isinstance(wait_timeout, bool) or wait_timeout <= 0:
        raise ServiceReleaseError("wait_timeout은 양의 정수여야 합니다")
    if not manifests or plan.get("service") not in manifests:
        raise ServiceReleaseError("고정한 현재 release manifest가 필요합니다")
    try:
        selected = manifests[plan["service"]]["groups"][plan["group"]]
        runtime = selected["runtime_services"]
        project, working_dir = selected["project"], selected["working_dir"]
        if (not runtime or plan["project"] != project
                or plan["runtime_services"] != runtime):
            raise ServiceReleaseError("선택한 runtime과 현재 release가 다릅니다")
        if only is not None:
            if only not in runtime:
                raise ServiceReleaseError("이 묶음에 없는 서비스입니다")
            runtime = [only]
        argv = plan["argv"]
        allowed = {"--project-name", "--project-directory", "--env-file", "-f"}
        if (not isinstance(argv, list) or argv[:2] != ["docker", "compose"]
                or len(argv) % 2 or any(not isinstance(value, str) for value in argv)
                or any(argv[index] not in allowed for index in range(2, len(argv), 2))):
            raise ServiceReleaseError("공식 Compose 인자 형식이 올바르지 않습니다")
        expected: dict[str, str] = {}
        for manifest in manifests.values():
            if any(group["project"] != project or group["working_dir"] != working_dir
                   for group in manifest["groups"].values()):
                raise ServiceReleaseError("같은 Compose project의 manifest만 사용할 수 있습니다")
            for name, image in manifest["images"].items():
                if name in expected:
                    raise ServiceReleaseError("소유 이미지 역할이 중복되었습니다")
                expected[name] = image["id"]
    except (KeyError, TypeError) as exc:
        raise ServiceReleaseError("고정한 Compose 계획 또는 manifest가 올바르지 않습니다") from exc
    transport = plan["service"] == "transport"
    prefix = ["docker"]
    environment = _environment()
    if transport:
        from kor_travel_docker_manager.services import transport_listener as net
        from kor_travel_docker_manager.services import transport_runtime as tr
        initial = tr.local_runtime(client, project, runtime)
        prefix = net.local_prefix()
        environment = net.local_environment()
        argv = [*prefix, *argv[1:]]
    before = _verify(manifests, client, stopped=only)
    if issues := _unhealthy(before):
        raise ServiceReleaseError("현재 release가 healthy여야 재생성할 수 있습니다: " + issues)
    try:
        secrets = _secrets(manifests)
    except (OSError, UnicodeError):
        secrets = None
    result: dict[str, Any] = {"service": plan["service"], "group": plan["group"],
                              "project": project, "success": False, "result": "failed"}
    try:
        configured = subprocess.run([*argv, "config", "--format", "json"],
                                    cwd=working_dir, env=environment, text=True,
                                    capture_output=True, check=False, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        result.update(error_type=type(exc).__name__,
                      stderr=_detail(getattr(exc, "stderr", None) or str(exc), secrets))
        return result
    if configured.returncode:
        result.update(returncode=configured.returncode, stderr=_detail(configured.stderr, secrets))
        return result
    try:
        resolved = json.loads(configured.stdout)
        if not isinstance(resolved, dict) or not isinstance(resolved.get("services"), dict):
            raise ValueError
        if secrets is not None:
            secrets.extend(_resolved_secrets(resolved))
        for name, expected_id in expected.items():
            reference = resolved["services"][name]["image"]
            if not isinstance(reference, str) or client.images.get(reference).attrs["Id"] != expected_id:
                raise ServiceReleaseError("resolved 소유 이미지가 현재 release와 다릅니다: " + name)
    except ServiceReleaseError:
        raise
    except Exception as exc:
        raise ServiceReleaseError("resolved Compose의 소유 이미지 ID를 확인할 수 없습니다") from exc
    if transport:
        check_transport = tr.preserve_current(client, manifests["transport"], plan["group"], resolved)
    result["images"] = expected
    # 검증된 tag도 ID로 고정해 resolve 뒤 tag 이동이 재생성 이미지를 바꾸지 못하게 한다.
    materialized = deepcopy(resolved)
    for name, image_id in expected.items():
        materialized["services"][name]["image"] = image_id
    payload = json.dumps(_escape_materialized_compose_environment_values(materialized),
                         ensure_ascii=False, separators=(",", ":"))
    command = [*prefix, "compose", "--project-name", project,
               "--project-directory", working_dir, "--env-file", "/dev/null", "-f", "-"]
    if not execute:
        # 실행 때는 `_run_mutation`이 같은 점검을 한다. 미리 보기에서도 막힐 이유를 보인다.
        preflight_capabilities(command, payload, runtime, env=environment)
        result.update(success=True, result="resolved")
        return result
    command += ["up", "-d", "--no-deps", "--no-build", "--pull", "never", "--force-recreate",
                "--wait", "--wait-timeout", str(wait_timeout), *runtime]
    if transport:
        check_transport()
    if transport and tr.local_runtime(client, project, runtime) != initial:
        raise ServiceReleaseError("재생성 전 Transport 대상이 변경되었습니다")
    try:
        completed, interrupted = _run_mutation(
            command, cwd=working_dir, env=environment, text=True, capture_output=True, check=False, input=payload,
        )
        result["returncode"] = completed.returncode
        if interrupted:
            result['interrupted_signals'] = interrupted
        # 전용 입력은 일반 환경 파일에 없고 Compose가 원문 일부를 오류에 담을 수 있다.
        if completed.returncode:
            result["stderr"] = "Transport 재생성 실패" if transport else _detail(completed.stderr, secrets)
    except OSError as exc:
        result.update(error_type=type(exc).__name__, stderr="Transport 실행 실패" if transport else _detail(str(exc), secrets))
    after = _verify(manifests, client, watch=service_release.RestartWatch())
    result["post_verification"] = after
    if result.get("returncode") == 0:
        healthy = all(value.get("result") == "healthy" for value in after.values())
        if transport:
            check_transport()
            current = tr.local_runtime(client, project, runtime)
            healthy = healthy and set(current.values()).isdisjoint(initial.values())
        result.update(success=healthy, result="healthy" if healthy else "drift")
    if result.get('interrupted_signals'):
        result.update(success=False, result='interrupted')
    return result
