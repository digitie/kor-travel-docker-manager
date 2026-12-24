import argparse
import json
import os
import sys
import time
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from kor_travel_docker_manager.cli_db_restore import register as register_db_restore
from kor_travel_docker_manager.services.c6c_deployment import (
    DeploymentContractError,
    manager_mutation_lock,
)
from kor_travel_docker_manager.services.compose_service import (
    compose_service,
    get_compose_path,
    get_env_path,
    rebuild_failure_stage,
)
from kor_travel_docker_manager.services.concierge_activation import (
    ConciergeActivationError,
    activate_canonical_concierge,
)
from kor_travel_docker_manager.services.docker_service import docker_service
from kor_travel_docker_manager.services.offbox_backup_sync import (
    OffboxSyncError,
    OffboxSyncNotConfiguredError,
    read_offbox_sync_status,
    sync_backups_offbox,
)
from kor_travel_docker_manager.services.path_presence import path_may_exist
from kor_travel_docker_manager.services.pinned_runtime_release import (
    RUNTIME_SOURCE_ROLES,
)
from kor_travel_docker_manager.services.registry import (
    TARGETS_CONFIG_ERRORS,
    RootEnvUnreadableError,
    list_targets,
    load_targets_config,
)
from kor_travel_docker_manager.services.runtime_execution_registry import (
    block_current_execution,
    load_runtime_execution_registry,
    migrate_execution_registry,
    rebind_execution_registry,
    runtime_execution_registry_path,
    trusted_manager_source_revision,
    verify_runtime_execution_registry,
    write_runtime_execution_registry,
)
from kor_travel_docker_manager.services.runtime_pair_rotation import (
    load_pending_runtime_pair_rotation,
    rollback_with_execution,
    rotate_pair_with_execution,
    rotate_single_role_with_execution,
)
from kor_travel_docker_manager.services.runtime_pin_registry import (
    RuntimePinRegistry,
    block_runtime_pinset,
    build_registry,
    load_runtime_pin_registry,
    packaged_seed_path,
    rollback_runtime_pin,
    rotate_runtime_pin,
    rotate_runtime_pin_pair,
    runtime_pin_registry_path,
    verify_runtime_pin_registry,
    write_runtime_pin_registry,
)
from kor_travel_docker_manager.services.runtime_pin_request import (
    MAX_REASON_LENGTH,
    clear_runtime_pin_request,
    discard_unreadable_runtime_pin_request,
    prospective_pinset_sha256,
    read_runtime_pin_request,
    runtime_pin_request_path,
)
from kor_travel_docker_manager.services.secret_scrub import (
    load_secret_environment,
    redact_secret_text,
    scrub_failure_structure,
    scrub_failure_text,
)
from kor_travel_docker_manager.services.standalone_backup import (
    BACKUP_ROLES,
    StandaloneBackupError,
    StandaloneBackupNotFoundError,
    create_standalone_backup,
    gc_standalone_backups,
    list_standalone_backups,
    plan_standalone_restore,
    rehearse_standalone_restore,
)
from kor_travel_docker_manager.services.trusted_install import (
    GLOBAL_MUTATION_LOCK_FD_ENV,
)


def _direct_ensure_aliases() -> set[str]:
    """`ktdctl <target>`처럼 target 이름을 바로 첫 인자로 주면 `ensure`로
    해석해 주는 축약 표기용 alias 집합.

    예전에는 이 값을 모듈 import 시점의 top-level 코드로 계산했다 — 그러면
    `list_targets()`가 즉시 실행되며 config 파일이 깨져 있을 때 `ktdctl --help`
    조차 argparse가 뜨기도 전에 raw traceback으로 죽었다. 실제로 필요한
    시점(`main()`의 dispatch 직전)까지 계산을 미루면, 그 호출부를 감싼
    try/except가 잘못된 config를 깔끔한 오류 메시지로 바꿔줄 수 있다.
    """

    return {
        alias for target in list_targets() for alias in [target["id"], *target.get("aliases", [])]
    }


# GM-09: 정본은 services/trusted_install.py다. lock **경로**는 여기 두지 않는다 —
# ADR-51 C-1부터 CLI는 `manager_mutation_lock()`으로만 잡으므로 경로 사본이 없다.
# 남는 것은 launcher가 물려주는 FD env 이름뿐이다(상속 허용 정책에만 쓴다).
_INHERITED_GLOBAL_MUTATION_LOCK_FD_ENV = GLOBAL_MUTATION_LOCK_FD_ENV


def _scrubbed_process_result(result: dict[str, Any]) -> dict[str, Any]:
    """명령 결과 전체(stdout·stderr·명령·중첩 결과)의 비밀을 가린다 — 원인 문구는 그대로 보인다."""

    scrubbed = scrub_failure_structure(result, get_env_path())
    return scrubbed if isinstance(scrubbed, dict) else result


def _emit_process_result(result: dict[str, Any], *, json_output: bool = False) -> int:
    result = _scrubbed_process_result(result)
    if json_output:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        stdout = result.get("stdout")
        stderr = result.get("stderr")
        if stdout:
            print(stdout, end="" if stdout.endswith("\n") else "\n")
        if stderr:
            print(stderr, end="" if stderr.endswith("\n") else "\n", file=sys.stderr)
    return int(result.get("returncode", 1))


def _cmd_targets_list(args: argparse.Namespace) -> int:
    targets = list_targets()
    if args.json:
        print(json.dumps(targets, ensure_ascii=False, indent=2))
        return 0

    for target in targets:
        sequence = " -> ".join(target.get("resolved_sequence", []))
        services = ", ".join(target.get("resolved_services", []))
        aliases = ", ".join(target.get("aliases", []))
        alias_text = f" aliases=[{aliases}]" if aliases else ""
        print(
            f"{target['id']}: {target['display_name']} "
            f"sequence=[{sequence}] services=[{services}]{alias_text}"
        )
    return 0


def _targets_config_error_text(exc: BaseException) -> str:
    """targets/자기 식별 실패의 한 줄. 비밀은 가리되, `.env`를 못 읽은 실패 자체는 그대로 낸다.

    `RootEnvUnreadableError`는 상수와 경로만 담는다. 가리기는 같은 `.env`를 읽어야 해서 이
    실패에서는 늘 원문을 숨기고, 운영자는 "process env에 KTDM_HOST를 두라"를 듣지 못한다.
    """

    if isinstance(exc, RootEnvUnreadableError):
        return str(exc)
    return scrub_failure_text(str(exc), get_env_path())


def _consumer_origin_env_violations(config: dict[str, Any]) -> list[str]:
    """설치된(또는 checkout의) compose를 원문으로 읽어 소비자 env를 찾고, root `.env` 재정의를 대조한다.

    compose 파일이 없으면(합성 targets만 있는 개발 fixture) 대조할 소비자가 없다 — 빈 목록.
    """
    from kor_travel_docker_manager.services._common.yaml_strict import (
        load_yaml_rejecting_duplicate_keys,
    )
    from kor_travel_docker_manager.services.consumer_origins import env_override_violations
    from kor_travel_docker_manager.services.registry import root_env_value

    compose_path = Path(get_compose_path())
    if not compose_path.is_file():
        return []
    compose = load_yaml_rejecting_duplicate_keys(compose_path.read_text(encoding="utf-8")) or {}
    return env_override_violations(compose, config, root_env_value)


def _rendered_value() -> Any:
    """compose와 같은 우선순위의 보간 값: 프로세스 env에 **있으면**(빈 값이어도) 그것, 없으면 compose가 읽는 `.env`
    (`get_env_path()` — `KOR_TRAVEL_DOCKER_MANAGER_ENV_FILE` 존중), 그다음 `${VAR:-default}`의 기본값."""
    from dotenv import dotenv_values

    env_path = Path(get_env_path())
    file_values = dotenv_values(env_path, interpolate=False) if env_path.is_file() else {}

    values = {name: value or "" for name, value in file_values.items()}
    values.update(os.environ)
    compose_path = Path(get_compose_path())
    if compose_path.is_file() and "${KTDM_DAGSTER_INSTANCE_CONFIG:-" in compose_path.read_text(encoding="utf-8"):
        from kor_travel_docker_manager.services.shared_dagster_instance import instance_environment

        values = instance_environment(values)

    def value(name: str) -> str | None:
        return values.get(name)

    return value


def _ops_ticket_secret_findings(config: dict[str, Any]) -> tuple[list[str], list[str]]:
    """이 호스트 운영 콘솔 앱의 ticket 비밀 대조(`services/ops_console.ticket_secret_findings`). compose가 없으면 이웃 비밀 대조만 뺀다."""
    from kor_travel_docker_manager.services import ops_console
    from kor_travel_docker_manager.services._common.yaml_strict import (
        load_yaml_rejecting_duplicate_keys,
    )
    from kor_travel_docker_manager.services.registry import current_host, root_env_value

    items = ops_console.apps_on_host(current_host(config), config)
    compose_path = Path(get_compose_path())
    services: dict[str, Any] = {}
    if compose_path.is_file():
        compose = load_yaml_rejecting_duplicate_keys(compose_path.read_text(encoding="utf-8")) or {}
        services = compose.get("services") or {}
    names = ops_console.neighbour_secret_names(services)
    neighbours = {item.app: names for item in items}
    return ops_console.ticket_secret_findings(items, root_env_value, neighbours)


def _host_edge_violations(config: dict[str, Any]) -> list[str]:
    """교차 호스트 compose 간선·무소유 서비스·plane 없는 합류(R7, T-MGR-NH NH-2). compose가 없으면 빈 목록."""
    from kor_travel_docker_manager.services._common.yaml_strict import (
        load_yaml_rejecting_duplicate_keys,
    )
    from kor_travel_docker_manager.services.host_edges import host_edge_violations

    compose_path = Path(get_compose_path())
    if not compose_path.is_file():
        return []
    compose = load_yaml_rejecting_duplicate_keys(compose_path.read_text(encoding="utf-8")) or {}
    return host_edge_violations(compose, config)


def _postgres_image_violations(config: dict[str, Any]) -> list[str]:
    """렌더된 PG 서버 이미지 == digest 핀 + PGDATA major(T-MGR-03 리뷰). compose가 없으면 빈 목록."""
    from kor_travel_docker_manager.services._common.yaml_strict import (
        load_yaml_rejecting_duplicate_keys,
    )
    from kor_travel_docker_manager.services.postgres_image import (
        declared_postgres_services,
        postgres_image_violations,
    )
    from kor_travel_docker_manager.services.workspace_digest import interpolate

    compose_path = Path(get_compose_path())
    if not compose_path.is_file():
        return []
    compose = load_yaml_rejecting_duplicate_keys(compose_path.read_text(encoding="utf-8")) or {}
    services = compose.get("services") or {}
    value = _rendered_value()
    declared = declared_postgres_services(config)
    rendered = {
        name: {"image": interpolate(str(services[name].get("image") or ""), value)}
        for name in declared
        if isinstance(services.get(name), dict)
    }
    return postgres_image_violations(rendered, declared)


def _workspace_digest_violations(config: dict[str, Any]) -> list[str]:
    """설치된 공용 Dagster workspace 파일의 sha256[:16] == digest env(T-MGR-02, 효과). compose가 없으면 빈 목록."""
    from kor_travel_docker_manager.services._common.yaml_strict import (
        load_yaml_rejecting_duplicate_keys,
    )
    from kor_travel_docker_manager.services.registry import get_project_root
    from kor_travel_docker_manager.services.workspace_digest import workspace_digest_violations

    compose_path = Path(get_compose_path())
    if not compose_path.is_file():
        return []
    compose = load_yaml_rejecting_duplicate_keys(compose_path.read_text(encoding="utf-8")) or {}
    from kor_travel_docker_manager.services.shared_dagster_instance import (
        validate_instance_consumers,
    )

    validate_instance_consumers(compose)
    return workspace_digest_violations(compose, config, Path(get_project_root()), _rendered_value())


def _cmd_targets_validate(args: argparse.Namespace) -> int:
    """GM-11 후속(docker-targets.yml 스키마 검증 잔여): `docs/docker-management.md`
    3절이 안내하던 별도 python 한 줄 pre-flight 검증(`load_targets_config()`를 직접
    import해 호출)을 전용 서브커맨드로 대체한다. `config/docker-targets.yml`을 편집한
    뒤 재기동 전에 `ktdctl targets validate`로 참조 무결성을 미리 확인할 수 있다."""

    try:
        config = load_targets_config()
    except TARGETS_CONFIG_ERRORS as exc:
        print(_targets_config_error_text(exc), file=sys.stderr)
        return 1

    # 좌표가 **실재하는지**는 여기서만, 그리고 **요청받았을 때만** 본다.
    #
    # 첫 판은 무조건 돌렸는데, 형제 저장소는 n150에만 있으므로 개발 checkout·CI·그
    # 밖의 모든 호스트에서 스키마가 완벽해도 exit 1이 됐다(적대 리뷰 2026-09-18 E-F3).
    # 이 명령은 문서가 "편집 후 재기동 **전에**" 쓰라고 규정한 정본 pre-flight라,
    # 거짓 실패가 곧 "내 편집이 틀렸다"는 잘못된 신호다.
    #
    # `_validate_targets_config`에 넣지 않는 이유는 따로다 — 그쪽은 모든 로드 경로에서
    # 도는 순수 스키마 검사여야 하고, 파일시스템 접근을 넣으면 오프라인 로드와 합성
    # 설정 검사가 함께 깨진다.
    def emit_validated() -> None:
        if getattr(args, "json", False):
            from kor_travel_docker_manager.services.registry import current_host, default_host

            print(json.dumps({
                "status": "ok",
                "host": current_host(config),
                "hosts": {name: {"addr": spec["addr"]}
                          for name, spec in config.get("hosts", {}).items()},
                "targets": {name: {"host": spec.get("host", default_host(config))}
                            for name, spec in config["targets"].items()},
            }, ensure_ascii=False))
        else:
            print("OK")

    # R2(T-MGR-01c): root `.env`가 소비자 origin을 registry 기대값과 다르게 재정의하면 거부한다. compose는 기본값만
    # 파생물로 갖고 `.env`는 그것을 조용히 가릴 수 있다 — 그 재정의가 플립을 따라가지 못하면 소비자가 옛 호스트를 부른다.
    try:
        override_violations = _consumer_origin_env_violations(config)
    except (*TARGETS_CONFIG_ERRORS, ValueError) as exc:
        # compose를 읽지 못하거나(권한·인코딩) 파싱하지 못해도 traceback이 아니라 한 줄로 끝낸다.
        print(f"consumer origin check: {_targets_config_error_text(exc)}", file=sys.stderr)
        return 1
    if override_violations:
        for line in override_violations:
            print(line, file=sys.stderr)
        return 1
    # T-MGR-02: 공용 plane이 마운트할 workspace 파일과 digest env가 어긋나면 plane이 unhealthy가 된다 — 설치 전에 멈춘다.
    try:
        digest_violations = _workspace_digest_violations(config)
    except (*TARGETS_CONFIG_ERRORS, ValueError) as exc:
        print(f"workspace digest check: {_targets_config_error_text(exc)}", file=sys.stderr)
        return 1
    if digest_violations:
        for line in digest_violations:
            print(line, file=sys.stderr)
        return 1
    # T-MGR-03: `.env`의 서버 이미지가 다른 major·floating tag면 재생성된 공용 PG가 PGDATA를 거부한다 — 설치 전에 멈춘다.
    try:
        image_violations = _postgres_image_violations(config)
    except (*TARGETS_CONFIG_ERRORS, ValueError) as exc:
        print(f"postgres image check: {_targets_config_error_text(exc)}", file=sys.stderr)
        return 1
    if image_violations:
        for line in image_violations:
            print(line, file=sys.stderr)
        return 1
    # T-MGR-NH NH-2(R7): 다른 호스트 서비스에 기대는 compose 간선은 그 호스트의 `up`이 남의 tenant를 되살리거나 loopback을
    # 비운다 — 플립 전에 멈춘다.
    try:
        edge_violations = _host_edge_violations(config)
    except (*TARGETS_CONFIG_ERRORS, ValueError) as exc:
        print(f"host edge check: {_targets_config_error_text(exc)}", file=sys.stderr)
        return 1
    if edge_violations:
        for line in edge_violations:
            print(line, file=sys.stderr)
        return 1
    # ADR-73 / common ADR-022: 이 호스트에 도는 운영 콘솔 앱의 ticket 서명 비밀. 비면 경고(실시간 채널 꺼짐·polling), 짧거나
    # 자리표시자거나 다른 비밀과 같으면 오류 — 앱 검증기가 조용히 거부해 채널이 꺼지거나 키 분리가 무너진다. 값은 내지 않는다.
    # 빈 키 경고는 운영 모드에서만 낸다(개발 checkout·CI의 validate는 root `.env`가 없는 게 정상이다). root `.env`를 읽지
    # 못하면(비-root 계정) 판정을 건너뛴다고 알리고 종료 코드는 바꾸지 않는다 — 선택 기능이 다른 검증을 막지 않게.
    from kor_travel_docker_manager.services.registry import (
        RootEnvUnreadableError,
        root_env_operating,
    )

    ticket_errors: list[str] = []
    ticket_warnings: list[str] = []
    try:
        ticket_errors, ticket_warnings = _ops_ticket_secret_findings(config)
    except RootEnvUnreadableError as exc:
        print(f"warning: ops ticket secret check skipped — {_targets_config_error_text(exc)}", file=sys.stderr)
    except (*TARGETS_CONFIG_ERRORS, ValueError) as exc:
        print(f"ops ticket secret check: {_targets_config_error_text(exc)}", file=sys.stderr)
        return 1
    if root_env_operating():
        for line in ticket_warnings:
            print(line, file=sys.stderr)
    if ticket_errors:
        # 옛 키 이전 경고(아래)가 오류에 가려지지 않게 먼저 낸다.
        try:
            from kor_travel_docker_manager.services.ops_console import telegram_migration_warnings
            from kor_travel_docker_manager.services.registry import root_env_value

            for line in telegram_migration_warnings(root_env_value):
                print(line, file=sys.stderr)
        except (*TARGETS_CONFIG_ERRORS, OSError, ValueError):
            pass
        for line in ticket_errors:
            print(line, file=sys.stderr)
        return 1
    # ADR-73: 공용 운영 Telegram 정본 키 이전 누락은 경고만 한다(설정 오류가 아니라 경보가 꺼진 상태다).
    try:
        from kor_travel_docker_manager.services.ops_console import telegram_migration_warnings
        from kor_travel_docker_manager.services.registry import root_env_value

        for line in telegram_migration_warnings(root_env_value):
            print(line, file=sys.stderr)
    except (*TARGETS_CONFIG_ERRORS, OSError, ValueError):
        pass

    if not getattr(args, "check_coordinates", False):
        emit_validated()
        return 0
    from kor_travel_docker_manager.services.registry import current_host, target_hosts

    # R5(ADR-58): 좌표는 호스트 상대다 — 이 호스트의 target만 본다. 다른 호스트의 target(odroid의 transport·`node`)
    # 좌표가 여기 없는 것은 정상이다.
    here = current_host(config)
    missing: list[str] = []
    for target_id, spec in (config.get("targets") or {}).items():
        external = spec.get("external_project")
        if not external or here not in target_hosts(target_id, config):
            continue
        working_dir = Path(str(external["working_dir"]))
        if not working_dir.is_dir():
            missing.append(f"targets.{target_id}.external_project.working_dir: {working_dir}")
            continue
        for name in external["config_files"]:
            candidate = working_dir / str(name)
            if not candidate.is_file():
                missing.append(
                    f"targets.{target_id}.external_project.config_files: {candidate}"
                )
    if missing:
        print("declared external coordinates do not exist here:", file=sys.stderr)
        for line in missing:
            print(f"  {line}", file=sys.stderr)
        return 1
    emit_validated()
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    try:
        result = compose_service.status_target(args.target)
    except ValueError as exc:
        _print_scrubbed_error(exc)
        return 2
    return _emit_process_result(result, json_output=args.json)


def _cmd_ensure(args: argparse.Namespace) -> int:
    try:
        result = compose_service.ensure_target(
            args.target,
            build=args.build,
            recreate=args.recreate,
            capture_output=not args.stream,
        )
    except ValueError as exc:
        _print_scrubbed_error(exc)
        return 2
    return _emit_process_result(result, json_output=args.json)


def _cmd_logs(args: argparse.Namespace) -> int:
    try:
        result = compose_service.logs(
            args.name,
            follow=args.follow,
            tail=args.tail,
            capture_output=not args.follow,
        )
    except ValueError as exc:
        # `logs`만 이 절이 없어서 `DeploymentContractError`가 raw traceback으로
        # 새어 나갔다(적대 리뷰 2026-09-18). 지금 그 경로는 "외부 target이 자기
        # 프로젝트에 runtime 서비스를 하나도 선언하지 않았다"는 거부다 — 설정 편집
        # 한 줄로 열리는 평범한 오설정이다.
        _print_scrubbed_error(exc)
        return 2
    omitted = result.get("omitted_projects") or []
    if omitted and not args.json:
        # 보여 주지 않은 것을 말하지 않으면 그것이 조용한 생략이다.
        print(
            f"note: {', '.join(omitted)} 프로젝트의 로그는 포함하지 않았습니다 "
            "(한 스트림으로 합칠 수 없습니다). 그 target을 따로 지정하세요.",
            file=sys.stderr,
        )
    return _emit_process_result(result, json_output=args.json)


def _cmd_action(args: argparse.Namespace) -> int:
    try:
        result = docker_service.control_container(args.container, args.action)
    except ValueError as exc:
        _print_scrubbed_error(exc)
        return 2
    # 없는 컨테이너를 만드는 경로는 compose 출력을 error·stdout·stderr에 싣는다.
    result = _scrubbed_process_result(result)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif result.get("success"):
        print(result.get("message", "ok"))
    else:
        print(result.get("error", "unknown error"), file=sys.stderr)
    return 0 if result.get("success") else 1


def _cmd_inspect(args: argparse.Namespace) -> int:
    result = docker_service.inspect_container(args.container)
    if not result.get("success"):
        print(result.get("error", "unknown error"), file=sys.stderr)
        return 1

    container = result["container"]
    if args.json:
        print(json.dumps(container, ensure_ascii=False, indent=2))
        return 0

    print(f"name: {container['name']}")
    print(f"image: {container.get('image')}")
    print(f"status: {container.get('status')}")
    print(f"role: {container.get('role')}")
    print(f"ports: {json.dumps(container.get('network', {}).get('ports', {}), ensure_ascii=False)}")
    print(f"mounts: {len(container.get('mounts', []))}")
    print(f"networks: {', '.join(container.get('network', {}).get('networks', {}).keys())}")
    return 0


def _scrubbed_message(exc: BaseException) -> str:
    """예외 문구를 가린다.

    계약 오류도 실패한 명령의 원문 tail을 실을 수 있다(ADR-51 잃는 보장 G-2) — 이 CLI는 예외 문구를
    그대로 찍지 않는다. `.env`를 읽지 못하면 문구 대신 그 사실만 돌려준다.
    """

    return scrub_failure_text(str(exc), get_env_path())


def _print_scrubbed_error(exc: BaseException) -> None:
    print(_scrubbed_message(exc), file=sys.stderr)


def _emit_failure_detail(exc: BaseException, *, label: str = "failure detail") -> None:
    """실패 원문(예외 체인 전체)을 비밀을 가린 채 stderr로 낸다(ADR-51 잃는 보장 G).

    원문이 없으면 원인을 찾으려고 파괴적 재구축을 계측한 채 다시 돌려야 했다. launcher는
    stderr를 root 0600 run 디렉터리에 남긴다. `.env`를 읽지 못하면 원문 대신 그 사실만 낸다.
    """

    try:
        environment = load_secret_environment(get_env_path())
    except (OSError, UnicodeError):
        print(
            f"{label} withheld: .env could not be read for redaction "
            "(run as a user who can read it, usually root, to see the cause)",
            file=sys.stderr,
        )
        return
    detail = "".join(traceback.format_exception(exc))
    print(f"{label} (redacted):\n" + redact_secret_text(detail, environment), file=sys.stderr)


def _cmd_pinvi_pair(args: argparse.Namespace) -> int:
    try:
        if not args.confirm:
            print(
                "pinvi-pair rebuild-pinned requires --confirm "
                "(no mutation was attempted)",
                file=sys.stderr,
            )
            return 2
        restart = bool(getattr(args, "restart", False))
        adopt = bool(getattr(args, "adopt_live_databases", False))
        reason = getattr(args, "reason", None)
        if (restart and adopt) or ((restart or adopt) != (reason is not None)):
            print(
                "pinvi-pair rebuild-pinned: --reason goes with exactly one of "
                "--restart or --adopt-live-databases (no mutation was attempted)",
                file=sys.stderr,
            )
            return 2
        result = compose_service.rebuild_pinned_runtime(
            restart_reason=reason if restart else None,
            adopt_reason=reason if adopt else None,
            prebuilt_only=args.prebuilt_only,
            accept_no_rollback=args.accept_no_rollback,
        )
        if not args.json:
            # launcher는 --json으로 경고를 받는다. 사람이 직접 돌릴 때도 보여야 한다.
            for warning in result.get("warnings", []):
                print(f"warning: {warning}", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001 - every failure leaves a JSON verdict and a scrubbed cause
        # 실패는 하나의 모양이다(ADR-51 잃는 보장 G). JSON은 판정과, 단계 안에서 났으면 그
        # 단계 이름만 싣는다. 원인은 가린 원문 traceback으로 stderr에 간다 — launcher가
        # root 0600 stderr.log에 남긴다. 봉인·journal 전후 분류·claim 해제는 사라졌다.
        stage = rebuild_failure_stage(exc)
        if args.json:
            payload = {"status": "failed"}
            if stage is not None:
                payload["stage"] = stage
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        elif stage is not None:
            print(f"pinned runtime rebuild failed at stage {stage}", file=sys.stderr)
        _emit_failure_detail(exc, label="pinned runtime failure detail")
        return 2
    return _emit_process_result(result, json_output=args.json)


def _cmd_pinvi_rollback(args: argparse.Namespace) -> int:
    """마지막 재구축의 PinVi를 바로 앞 이미지로 되돌린다. DB는 그대로 둔다."""

    if args.dry_run == args.confirm:
        print(
            "pinvi-pair rollback-pinvi requires exactly one of --dry-run or --confirm "
            "(no mutation was attempted)",
            file=sys.stderr,
        )
        return 2
    try:
        result = compose_service.rollback_pinvi(dry_run=args.dry_run)
    except Exception as exc:  # noqa: BLE001 - every failure leaves a verdict and a scrubbed cause
        if args.json:
            print(json.dumps({"status": "failed"}, ensure_ascii=False, indent=2))
        _emit_failure_detail(exc, label="PinVi rollback failure detail")
        return 2
    if not args.json:
        summary = (f"PinVi {result['outcome']}: {result['from_revision'][:8]} -> {result['to_revision'][:8]}"
                   f" ({', '.join(result['services'])})\n")
        result = {**result, "stdout": summary}
    return _emit_process_result(result, json_output=args.json)


def _plane_converge_summary(result: dict[str, Any]) -> str:
    lines = [f"shared Dagster plane: {result.get('outcome')}"]
    drift = result.get("drift") or {}
    health = result.get("health") or {}
    for service in result.get("services") or []:
        reasons = drift.get(service) or []
        state = "current" if not reasons else "; ".join(reasons)
        suffix = f" [health: {health[service]}]" if service in health else ""
        lines.append(f"  {service}: {state}{suffix}")
    for service, reasons in (result.get("remaining_drift") or {}).items():
        if reasons:
            lines.append(f"  {service} still differs after recreate: {'; '.join(reasons)}")
    for service, state in (result.get("images") or {}).items():
        lines.append(f"  {service} image: {state}")
    return "\n".join(lines) + "\n"


def _cmd_dagster_instance_config(args: argparse.Namespace) -> int:
    """외부 공식 배포에도 동일 호스트 instance 경로와 원문 SHA를 전달한다."""
    from kor_travel_docker_manager.services.shared_dagster_instance import (
        prepare_shared_dagster_instance,
        shared_dagster_instance,
    )

    try:
        config = (prepare_shared_dagster_instance() if args.instance_action == "prepare"
                  else shared_dagster_instance())
    except Exception:  # noqa: BLE001 - 파일/설정/권한 오류의 원문을 공개하지 않는다.
        print("shared Dagster instance configuration is unavailable", file=sys.stderr)
        return 2
    print(json.dumps(config.as_dict(), ensure_ascii=False))
    return 0


def _cmd_dagster_plane_converge(args: argparse.Namespace) -> int:
    """공용 Dagster plane만 설치된 release의 render로 맞춘다(재구축과 같은 lock·환경 계약)."""

    if args.dry_run == args.confirm:
        print(
            "dagster-plane converge requires exactly one of --dry-run or --confirm "
            "(no mutation was attempted)",
            file=sys.stderr,
        )
        return 2
    # launcher가 물려준 lock을 쓰는 것은 재구축 one-shot뿐이다 — 이 명령은 G가 비어 있을 때만 돈다.
    if os.environ.get(_INHERITED_GLOBAL_MUTATION_LOCK_FD_ENV, ""):
        print(
            "dagster-plane converge does not run under an inherited Manager mutation lock "
            "(no mutation was attempted)",
            file=sys.stderr,
        )
        return 2
    try:
        result = compose_service.converge_shared_dagster_plane(dry_run=args.dry_run)
    except Exception as exc:  # noqa: BLE001 - every failure leaves a verdict and a scrubbed cause
        if args.json:
            print(json.dumps({"status": "failed"}, ensure_ascii=False, indent=2))
        _emit_failure_detail(exc, label="dagster plane converge failure detail")
        return 2
    if not args.json:
        result = {**result, "stdout": _plane_converge_summary(result)}
    return _emit_process_result(result, json_output=args.json)


def _cmd_activate_canonical_concierge(args: argparse.Namespace) -> int:
    if not args.confirm:
        print(
            "compose-boundary activate-concierge requires --confirm "
            "(no mutation was attempted)",
            file=sys.stderr,
        )
        return 2
    try:
        activate_canonical_concierge()
    except ConciergeActivationError as exc:
        _print_scrubbed_error(exc)
        return 2
    print("canonical Concierge recreated from the single-file boundary")
    return 0


def _positive_int(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an integer: {raw!r}") from exc
    if value <= 0:
        raise argparse.ArgumentTypeError(f"must be a positive integer: {raw!r}")
    return value


def _cmd_db_backup_create(args: argparse.Namespace) -> int:
    if args.expected_dump_bytes is not None:
        # 디스크 확인의 추정을 사람이 바꿨다는 사실은 cron 로그에도 남아야 한다.
        print(
            f"{args.role}: free-space check uses --expected-dump-bytes "
            f"{args.expected_dump_bytes} instead of the estimate",
            file=sys.stderr,
        )
    try:
        manifest = create_standalone_backup(
            args.role, timeout=args.timeout, expected_dump_bytes=args.expected_dump_bytes
        )
    except StandaloneBackupError as exc:
        _print_scrubbed_error(exc)
        return 2
    if args.json:
        print(json.dumps(manifest.to_json(), ensure_ascii=False, indent=2))
    else:
        print(
            f"{manifest.role}: {manifest.backup_filename} "
            f"({manifest.byte_size} bytes, {manifest.duration_sec:.1f}s, "
            f"toc={manifest.toc_entry_count}, alembic={manifest.alembic_head or 'unknown'}, "
            f"sha256={manifest.sha256[:12]}...)"
        )
    return 0


def _cmd_db_backup_list(args: argparse.Namespace) -> int:
    try:
        manifests = list_standalone_backups(args.role)
    except StandaloneBackupError as exc:
        _print_scrubbed_error(exc)
        return 2
    if args.json:
        print(json.dumps([m.to_json() for m in manifests], ensure_ascii=False, indent=2))
        return 0
    if not manifests:
        print(f"no backups for role {args.role}")
        return 0
    for manifest in manifests:
        created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(manifest.created_at_unix))
        print(
            f"{created_at}  {manifest.role:16s}  {manifest.byte_size:>14d}B  "
            f"alembic={manifest.alembic_head or 'unknown':16s}  "
            f"{manifest.sha256[:12]}…  {manifest.backup_filename}"
        )
    return 0


def _cmd_db_backup_gc(args: argparse.Namespace) -> int:
    try:
        outcome = gc_standalone_backups(args.role, keep=args.keep)
    except StandaloneBackupError as exc:
        _print_scrubbed_error(exc)
        return 2
    if args.json:
        print(
            json.dumps(
                {"role": args.role, **outcome.to_json()},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    if outcome.deleted:
        print(f"deleted {len(outcome.deleted)} backup(s): {', '.join(outcome.deleted)}")
    # 회전과 잔해 수거를 합쳐 세면 "왜 예상보다 많이 지워졌나"를 알 수 없다.
    if outcome.orphans_removed:
        print(
            f"removed {len(outcome.orphans_removed)} orphaned dump(s) left by an interrupted "
            f"backup: {', '.join(outcome.orphans_removed)}"
        )
    # 다른 instance에서 뜬 dump는 회전하지 않는다. 매번 보여 줘야 사람이 옮긴다.
    if outcome.other_instance_kept:
        print(
            f"kept {len(outcome.other_instance_kept)} dump(s) taken from another instance "
            f"(not rotated; archive them by hand): {', '.join(outcome.other_instance_kept)}"
        )
    if outcome.total == 0:
        print("nothing to delete")
    return 0


def _pin_actor() -> str:
    """회전 주체를 감사 기록에 남긴다."""

    import getpass

    try:
        return getpass.getuser()
    except Exception:  # pragma: no cover - 사용자 정보가 없는 환경
        return f"uid:{os.getuid()}" if hasattr(os, "getuid") else "unknown"


def _print_pin_command_failure(detail: str, *, json_output: bool) -> None:
    """pin 계열 명령이 실패했을 때 --json이면 stdout에도 JSON을 낸다.

    `pin show-pending`이 먼저 지킨 계약("--json은 어떤 경로에서도 stdout에 JSON만
    낸다")을 init/show/verify/rotate/rotate-pair/block/rollback/apply-pending도
    지키게 한다 — 그러지 않으면 실패 시 stdout이 비어 `| jq`가 죽는다.

    detail은 명령 원문 tail을 실을 수 있어(ADR-51 잃는 보장 G) 두 출력 모두 가린다.
    """

    detail = scrub_failure_text(detail, get_env_path())
    if json_output:
        print(json.dumps({"status": "failed", "detail": detail}, ensure_ascii=False))
    print(detail, file=sys.stderr)


def _print_pin_registry_failure(exc: DeploymentContractError, *, json_output: bool) -> None:
    """DeploymentContractError를 _print_pin_command_failure의 detail로 넘긴다."""

    _print_pin_command_failure(str(exc), json_output=json_output)


def _print_registry(registry: Any, *, json_output: bool) -> None:
    if json_output:
        print(json.dumps(registry.to_payload(), ensure_ascii=False, indent=2))
        return
    print(f"pinset   {registry.pinset_sha256}")
    print(f"map      {registry.map_revision}")
    print(f"pinvi    {registry.pinvi_revision}")
    print(f"rotated  {registry.rotated_at} by {registry.rotated_by}")
    print(f"reason   {registry.reason}")
    if registry.is_unconditionally_blocked_pinset(registry.pinset_sha256):
        print()
        print("⚠ 현재 고정된 pinset은 legacy source terminal 감사 기록을 가집니다.")
        print("  기존 source candidate를 다시 실행할 수는 없습니다. v6 execution migration 뒤에는")
        print("  'ktdctl pin verify'가 새 trusted implementation의 실행 가능 여부를 판정합니다.")
        print()
    blocked = registry.effective_blocked_pinsets
    if blocked:
        print(f"blocked  {len(blocked)} pinset(s):")
        for entry in blocked:
            scope = f" phase={entry.phase}" if entry.phase else ""
            marker = " <- CURRENT" if entry.pinset_sha256 == registry.pinset_sha256 else ""
            print(f"  - {entry.pinset_sha256}{scope}{marker}")
            print(f"    {entry.reason}")
    if registry.history:
        print(f"history  {len(registry.history)} rotation(s), latest first:")
        for entry in reversed(registry.history[-5:]):
            print(f"  - {entry.rotated_at} {entry.pinset_sha256[:12]}... {entry.reason}")


def _cmd_pin_init(args: argparse.Namespace) -> int:
    if not args.confirm:
        print("pin init requires --confirm (no file was written)", file=sys.stderr)
        return 2
    path = runtime_pin_registry_path()
    try:
        with _runtime_pin_mutation_lock():
            # 존재 여부와 history/blocked 목록은 모두 같은 lock 안에서 읽는다. 밖에서
            # 읽으면 다른 회전이 끝난 뒤 stale `--force` reseed가 그 terminal 이력을
            # 지울 수 있다.
            if path.exists() and not args.force:
                print(
                    f"runtime pin registry already exists at {path.name}; refusing to overwrite "
                    "(use --force only to reseed a host)",
                    file=sys.stderr,
                )
                return 2
            existing = None
            if path.exists():
                try:
                    existing = load_runtime_pin_registry(path=path)
                except DeploymentContractError:
                    existing = None
                if existing is not None and existing.history:
                    print(
                        f"기존 registry의 회전 이력 {len(existing.history)}건을 승계합니다 "
                        "(이전 상태는 digest 이름으로 보존됩니다).",
                    )
            seed = load_runtime_pin_registry(path=Path(args.seed))
            registry = build_registry(
                release_version=seed.release_version,
                map_revision=seed.map_revision,
                pinvi_revision=seed.pinvi_revision,
                rotated_by=_pin_actor(),
                reason=args.reason,
                # 재시딩이 이력과 차단 목록을 지우면 롤백 소스와 terminal 규율이 함께
                # 사라진다. 기존 값이 있으면 승계하고, 이전 상태도 보존한다.
                history=existing.history if existing is not None else (),
                # declared 목록만 승계한다. 코드 하한선은 파일이 아니라 코드가 소유하므로
                # 파일에 적어 넣으면 사람이 지울 수 있는 값이 되어 하한선이 아니게 된다.
                blocked_pinsets=(
                    existing.blocked_pinsets if existing is not None else seed.blocked_pinsets
                ),
            )
            write_runtime_pin_registry(
                registry, path=path, preserve_previous=existing is not None
            )
    except DeploymentContractError as exc:
        _print_pin_registry_failure(exc, json_output=args.json)
        return 2
    print(f"runtime pin registry bootstrapped at {path.name}")
    _print_registry(registry, json_output=args.json)
    return 0


def _cmd_source_status(args: argparse.Namespace) -> int:
    """배포 provenance를 사람 말로 출력한다. 관측만 하므로 --confirm이 없다."""

    from kor_travel_docker_manager.services.source_status import collect_source_status

    payload = collect_source_status(force_refresh=args.refresh)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        summary = payload["summary"]
        print(f"요약: {summary['text']}")
        if summary.get("next_action"):
            print(f"다음: {summary['next_action']}")
        print()

        def line(label: str, row: dict[str, Any]) -> None:
            print(f"  {label:22s} {row.get('human', {}).get('text', '')}")

        line("설치 기록", payload["manager"])
        for row in payload["checkouts"]:
            line(f"작업 사본 {row['label']}", row)
        for row in payload["running_images"]:
            line(f"실행 중 {row['label']}", row)
        for row in payload["contracts"]:
            line(row["title"], row)
        line(payload["environment"]["title"], payload["environment"])
    # 관측 결과가 '조치 필요'면 비정상 종료로 알린다 — 스크립트에서 게이트로 쓸 수 있다.
    return 1 if payload["summary"]["level"] == "action_required" else 0


def _cmd_pin_show(args: argparse.Namespace) -> int:
    try:
        registry = load_runtime_pin_registry()
    except DeploymentContractError as exc:
        _print_pin_registry_failure(exc, json_output=args.json)
        return 2
    _print_registry(registry, json_output=args.json)
    return 0


def _cmd_pin_verify(args: argparse.Namespace) -> int:
    try:
        report = verify_runtime_pin_registry()
        pending_rotation = load_pending_runtime_pair_rotation()
    except DeploymentContractError as exc:
        _print_pin_registry_failure(exc, json_output=args.json)
        return 2
    # v6 generation 공개 사본은 더 읽지 않는다(ADR-51 D-1). 배포가 끝났는지는 M05 driver가
    # root-only `deploy-status.json`으로 직접 확인한다 — 여기서 종료 코드는 pin·execution
    # registry, 회전 intent, runtime-pins 공개 사본만으로 정한다.
    execution_binding = "missing"
    execution_terminal = True
    execution_public_copy = "missing"
    execution_source_pinset: str | None = None
    registry_blocks_execution_source = False
    try:
        execution_registry = load_runtime_execution_registry()
        execution_report = verify_runtime_execution_registry()
        execution_public_copy = str(execution_report["execution_public_copy"])
        current_pins = load_runtime_pin_registry()
        execution_source_pinset = execution_registry.current.source_pinset_sha256
        # execution이 가리키는 pinset이 registry에서 terminal이면 rollback --to 그 pinset이
        # 거부되므로, stale 안내가 rollback을 주면 안 된다(아래에서 rotate-pair로 유도).
        registry_blocks_execution_source = current_pins.is_blocked_pinset(
            execution_source_pinset
        )
        if execution_registry.current_matches(
            pins=current_pins,
            manager_source_revision=trusted_manager_source_revision(),
        ):
            execution_binding = "current"
        elif (
            execution_registry.current.source_pinset_sha256 == current_pins.pinset_sha256
            and execution_registry.current.map_revision == current_pins.map_revision
            and execution_registry.current.pinvi_revision == current_pins.pinvi_revision
        ):
            # source(pinset·두 revision)는 일치하고 trusted Manager revision만 달라진
            # 상태다 — trusted Manager release 업그레이드의 표준 경로. 해법은 rebind이지
            # rollback/rotate-pair가 아니다(그 둘은 불필요한 source SHA 변경을 강제하고,
            # rollback --to <현재 pinset>은 "already uses this pinset"으로 항상 실패한다).
            execution_binding = "manager_drift"
        else:
            execution_binding = "stale"
        execution_terminal = execution_registry.is_unconditionally_blocked_current()
    except DeploymentContractError:
        execution_binding = "invalid"
    report["execution_binding"] = execution_binding
    report["current_execution_is_blocked"] = execution_terminal
    report["execution_public_copy"] = execution_public_copy
    report["pair_rotation"] = "pending" if pending_rotation is not None else "idle"
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for key, value in report.items():
            print(f"{key:24s} {value}")
    exit_code = 0
    if report.get("current_pinset_is_blocked") and execution_binding != "current":
        print(
            "현재 고정된 pinset에 옛 재시도 금지 기록이 있습니다. ADR-51 뒤 "
            "rebuild-pinned는 이 기록을 경고로만 남깁니다 — 이 종료 코드는 그 기록을 "
            "게이트로 삼는 M05 하네스용입니다. M05에도 필요하면 'ktdctl pin rotate-pair'로 "
            "새 pair를 고정하세요.",
            file=sys.stderr,
        )
        exit_code = 1
    if execution_binding == "manager_drift":
        # source는 그대로고 trusted Manager revision만 바뀐 표준 업그레이드 경로.
        # rebind가 정본이다(2026-08-29 ADR). rollback/rotate-pair를 안내하면 불필요한
        # source SHA 변경을 강제하고, rollback --to <현재 pinset>은 항상 거부된다.
        print(
            "trusted Manager release가 바뀌어 execution binding이 갱신되어야 합니다. "
            "복구: 'ktdctl pin rebind-execution'으로 현재 source pinset에 새 Manager "
            "release를 재결박하세요(rebuild·source 회전 불필요).",
            file=sys.stderr,
        )
        exit_code = 1
    elif execution_binding == "stale":
        # stale에는 여러 하위 상태가 있고, 잘못된 안내는 항상 거부되는 명령을 준다.
        if pending_rotation is not None:
            # v5는 썼고 v6는 못 쓴 crash 창이다. rollback/rotate-pair는 durable
            # intent가 막아 둘 다 거부된다 — 실제 복구는 같은 명령의 재실행이다.
            print(
                "직전 pair 회전이 중단돼 durable intent가 남아 있습니다. 복구: "
                "중단된 그 명령(pin rotate-pair 또는 apply-pending)을 같은 인자로 다시 "
                "실행하면 미완 transaction이 끝까지 반영됩니다.",
                file=sys.stderr,
            )
        elif execution_source_pinset is not None and registry_blocks_execution_source:
            # execution이 가리키는 pinset이 terminal이라 rollback이 거부된다.
            # 유일한 전진 경로는 새 pair 회전이다.
            print(
                "execution이 가리키는 source pinset이 재시도 금지 상태라 rollback이 "
                "거부됩니다. 'ktdctl pin rotate-pair'로 새 Map/PinVi pair를 고정하세요.",
                file=sys.stderr,
            )
        else:
            # source(pinset 또는 revision)가 실제로 어긋난 일반 경우. rebind는 동일
            # source pinset 전용이라 이 상태를 못 고친다.
            print(
                "runtime execution binding이 source registry와 어긋납니다. 복구: "
                f"'ktdctl pin rollback --to {execution_source_pinset}'으로 source를 "
                "execution이 가리키는 pinset으로 되돌리거나(치유형 — execution은 보존), "
                "'ktdctl pin rotate-pair'로 새 pair를 고정하세요.",
                file=sys.stderr,
            )
        exit_code = 1
    elif execution_binding != "current":
        print(
            "runtime execution binding is missing or invalid; root must migrate "
            "('ktdctl pin migrate-execution-v6') or repair it before a runtime mutation",
            file=sys.stderr,
        )
        exit_code = 1
    elif execution_terminal:
        print(
            "현재 Manager-aware execution은 재시도 금지 상태입니다 — 새 trusted Manager "
            "release 뒤 'ktdctl pin rebind-execution'으로만 새 실행을 결박하세요.",
            file=sys.stderr,
        )
        exit_code = 1
    if execution_public_copy != "current":
        print(
            "runtime execution public copy is missing, malformed, or stale; root must "
            "repair the execution binding before a runtime mutation",
            file=sys.stderr,
        )
        exit_code = 1
    if pending_rotation is not None:
        print(
            "runtime pair rotation is incomplete; resume the same root 'ktdctl pin "
            "rotate-pair' command before a runtime mutation",
            file=sys.stderr,
        )
        exit_code = 1
    if report.get("published_copy") != "current":
        # 사본 부재는 stale보다 나쁘다 — 조회 API가 영구적으로 unknown/degraded가 된다.
        print(
            f"published copy is {report.get('published_copy')}; the read-only API cannot "
            "report the authoritative pin until a root pin command refreshes it",
            file=sys.stderr,
        )
        exit_code = 1
    return exit_code


def _print_execution_registry(registry: Any, *, json_output: bool) -> None:
    if json_output:
        print(json.dumps(registry.to_payload(), ensure_ascii=False, indent=2))
        return
    current = registry.current
    print(f"execution  {current.execution_identity_sha256}")
    print(f"source-pin {current.source_pinset_sha256}")
    print(f"manager    {current.manager_source_revision}")
    print(f"bound      {current.bound_at} by {current.bound_by}")
    print(f"reason     {current.reason}")
    print(f"terminal   {registry.is_unconditionally_blocked_current()}")


def _cmd_pin_migrate_execution(args: argparse.Namespace) -> int:
    if not args.confirm:
        print("pin migrate-execution-v6 requires --confirm", file=sys.stderr)
        return 2
    if not _running_as_root():
        print("pin migrate-execution-v6 requires root", file=sys.stderr)
        return 2
    try:
        with _runtime_pin_mutation_lock():
            try:
                load_runtime_execution_registry()
            except DeploymentContractError:
                pass
            else:
                print("runtime execution registry already exists; migration is refused", file=sys.stderr)
                return 2
            pins = load_runtime_pin_registry()
            # v5 terminal에는 Manager revision provenance가 없다. 기존 source audit은
            # 그대로 두고, 이 trusted release의 새 v6 execution만 생성한다. 그래서
            # legacy verdict를 임의의 과거 Manager execution으로 위조하지 않는다.
            registry = migrate_execution_registry(
                pins=pins,
                manager_source_revision=trusted_manager_source_revision(),
                bound_by=_pin_actor(),
                reason=args.reason,
            )
            write_runtime_execution_registry(registry)
    except DeploymentContractError as exc:
        _print_scrubbed_error(exc)
        return 2
    _print_execution_registry(registry, json_output=args.json)
    return 0


def _cmd_pin_rebind_execution(args: argparse.Namespace) -> int:
    if not args.confirm:
        print("pin rebind-execution requires --confirm", file=sys.stderr)
        return 2
    if not _running_as_root():
        print("pin rebind-execution requires root", file=sys.stderr)
        return 2
    try:
        with _runtime_pin_mutation_lock():
            trusted_revision = trusted_manager_source_revision()
            if args.expected_manager_revision != trusted_revision:
                print(
                    "expected Manager revision differs from the trusted installed release",
                    file=sys.stderr,
                )
                return 2
            registry = rebind_execution_registry(
                registry=load_runtime_execution_registry(),
                pins=load_runtime_pin_registry(),
                manager_source_revision=trusted_revision,
                bound_by=_pin_actor(),
                reason=args.reason,
            )
            write_runtime_execution_registry(registry)
    except DeploymentContractError as exc:
        _print_scrubbed_error(exc)
        return 2
    _print_execution_registry(registry, json_output=args.json)
    return 0


def _cmd_pin_show_execution(args: argparse.Namespace) -> int:
    try:
        registry = load_runtime_execution_registry()
    except DeploymentContractError as exc:
        _print_scrubbed_error(exc)
        return 2
    _print_execution_registry(registry, json_output=args.json)
    return 0


def _cmd_pin_block_execution(args: argparse.Namespace) -> int:
    """현재 verified execution만 idempotent하게 terminal 처리한다."""

    if not args.confirm:
        print("pin block-execution requires --confirm", file=sys.stderr)
        return 2
    if not _running_as_root():
        print("pin block-execution requires root", file=sys.stderr)
        return 2
    try:
        with _runtime_pin_mutation_lock(allow_inherited_terminal_block=True):
            pins = load_runtime_pin_registry()
            registry = load_runtime_execution_registry()
            trusted_revision = trusted_manager_source_revision()
            if not registry.current_matches(
                pins=pins, manager_source_revision=trusted_revision
            ):
                print("current runtime execution binding is stale", file=sys.stderr)
                return 2
            updated = block_current_execution(
                registry=registry, reason=args.reason, phase=args.phase
            )
            write_runtime_execution_registry(updated)
    except DeploymentContractError as exc:
        _print_scrubbed_error(exc)
        return 2
    _print_execution_registry(updated, json_output=args.json)
    return 0


def _print_rotation_write_failure(exc: OSError, *, json_output: bool) -> None:
    """registry write 도중의 I/O 실패를 traceback 없이 복구 경로와 함께 보고한다.

    durable intent가 남아 있으므로 같은 명령 재실행이 미완 transaction을 재개한다 —
    이를 모르면 운영자는 절반 기록된 상태를 수동으로 수술하려 든다. --json이면
    이 실패도 stdout에 {"status": "failed", ...}로 낸다 — DeploymentContractError만
    그 계약을 지키고 OSError는 예외로 남으면 자동화가 성공/실패를 구분하지 못한다.
    """

    detail = f"registry write failed: {exc}"
    if json_output:
        print(json.dumps({"status": "failed", "detail": detail}, ensure_ascii=False))
    print(detail, file=sys.stderr)
    print(
        "durable intent가 남아 있으면 같은 명령을 다시 실행해 미완 transaction을 "
        "재개하세요. 'ktdctl pin verify'로 현재 상태를 확인할 수 있습니다.",
        file=sys.stderr,
    )


def _uses_execution_registry() -> bool:
    """Manager-aware v6 execution registry를 가진 host인지 판별한다.

    v6 파일이 존재하는데 읽기 불가면 legacy host로 오인해 v5만 회전하는 일이 없도록
    예외를 전파한다.
    """

    try:
        load_runtime_execution_registry()
    except DeploymentContractError:
        # `.exists()`는 symlink를 따라가므로 dangling symlink에서 False가 되고, 권한이 없어도 False라서
        # v6 host를 legacy로 오인(fail-open)한다. 링크 자체의 존재를 본다.
        if path_may_exist(runtime_execution_registry_path()):
            raise
        return False
    return True


def _rotate_single_role_source(
    *, role: str, revision: str, reason: str, rotated_by: str, block_previous: bool
) -> RuntimePinRegistry:
    """단일 role 회전을 host 세대에 맞는 writer로 보낸다.

    v6 host에서 v5만 회전하면 execution binding이 stale이 되어 모든 runtime mutation이
    fail-close된다. 그래서 v6 host는 durable intent 아래 v5/v6를 함께 회전하고,
    pending intent가 남아 있으면 같은 target의 재개만 transaction helper가 허용한다.
    legacy host는 기존 v5 단독 회전을 유지한다.
    """

    if load_pending_runtime_pair_rotation() is not None or _uses_execution_registry():
        return rotate_single_role_with_execution(
            role=role,
            revision=revision,
            manager_source_revision=trusted_manager_source_revision(),
            reason=reason,
            rotated_by=rotated_by,
            block_previous=block_previous,
        )
    return rotate_runtime_pin(
        role=role,
        revision=revision,
        reason=reason,
        rotated_by=rotated_by,
        block_previous=block_previous,
    )


def _cmd_pin_rotate(args: argparse.Namespace) -> int:
    if not args.confirm:
        print("pin rotate requires --confirm (no file was written)", file=sys.stderr)
        return 2
    try:
        with _runtime_pin_mutation_lock(allow_pending_pair_recovery=True):
            registry = _rotate_single_role_source(
                role=args.role,
                revision=args.revision,
                reason=args.reason,
                rotated_by=_pin_actor(),
                block_previous=args.block_previous,
            )
    except DeploymentContractError as exc:
        _print_pin_registry_failure(exc, json_output=args.json)
        return 2
    except OSError as exc:
        _print_rotation_write_failure(exc, json_output=args.json)
        return 2
    print(f"rotated {args.role} pin; new pinset {registry.pinset_sha256}")
    _print_registry(registry, json_output=args.json)
    return 0


class _Once(argparse.Action):
    """회전 승인과 M05 사전 검사 대상의 중복 지정을 거부한다."""

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            raise argparse.ArgumentError(self, "duplicate rotation argument")
        setattr(namespace, self.dest, values)


def _cmd_pin_rotate_pair(args: argparse.Namespace) -> int:
    if not args.confirm:
        print("pin rotate-pair requires --confirm (no file was written)", file=sys.stderr)
        return 2
    try:
        with _runtime_pin_mutation_lock(allow_pending_pair_recovery=True):
            if args.expect_current is not None:
                from kor_travel_docker_manager.services.rotation_precondition import (
                    check_rotation_precondition,
                )

                check_rotation_precondition(args.expect_current, trusted_manager_source_revision())
            # v6 private 파일이 partial write에서 사라졌더라도 durable intent가 있으면
            # 이를 legacy host로 오인하면 안 된다. recovery helper만 exact target을
            # 허용하므로 intent를 먼저 판별해 같은 pair 재개/다른 pair 거부를 보장한다.
            if load_pending_runtime_pair_rotation() is not None:
                registry = rotate_pair_with_execution(
                    map_revision=args.map_revision,
                    pinvi_revision=args.pinvi_revision,
                    manager_source_revision=trusted_manager_source_revision(),
                    reason=args.reason,
                    rotated_by=_pin_actor(),
                    block_previous=args.block_previous,
                )
                print(f"rotated Map/PinVi pair; new pinset {registry.pinset_sha256}")
                _print_registry(registry, json_output=args.json)
                return 0
            if not _uses_execution_registry():
                # v6 migration 전 host는 source registry만 회전한다. migration command가
                # 해당 source pair의 첫 execution을 별도로 만든다.
                registry = rotate_runtime_pin_pair(
                    map_revision=args.map_revision,
                    pinvi_revision=args.pinvi_revision,
                    reason=args.reason,
                    rotated_by=_pin_actor(),
                    block_previous=args.block_previous,
                )
            else:
                # v6 host는 별도 v5/v6 파일을 순차적으로 "성공" 처리하지 않는다.
                # helper가 durable intent·idempotent recovery를 소유하며, 여기서는
                # legacy 여부만 판별한다.
                registry = rotate_pair_with_execution(
                    map_revision=args.map_revision,
                    pinvi_revision=args.pinvi_revision,
                    manager_source_revision=trusted_manager_source_revision(),
                    reason=args.reason,
                    rotated_by=_pin_actor(),
                    block_previous=args.block_previous,
                )
    except DeploymentContractError as exc:
        _print_pin_registry_failure(exc, json_output=args.json)
        return 2
    except OSError as exc:
        _print_rotation_write_failure(exc, json_output=args.json)
        return 2
    print(f"rotated Map/PinVi pair; new pinset {registry.pinset_sha256}")
    _print_registry(registry, json_output=args.json)
    return 0


def _cmd_pin_block(args: argparse.Namespace) -> int:
    if not args.confirm:
        print("pin block requires --confirm (no file was written)", file=sys.stderr)
        return 2
    if not _running_as_root():
        print("pin block requires root", file=sys.stderr)
        return 2
    try:
        with _runtime_pin_mutation_lock():
            registry = block_runtime_pinset(
                pinset_sha256=args.pinset,
                reason=args.reason,
                map_revision=args.map_revision,
                pinvi_revision=args.pinvi_revision,
                phase=args.phase,
            )
    except DeploymentContractError as exc:
        _print_pin_registry_failure(exc, json_output=args.json)
        return 2
    print(f"pinset {args.pinset} is now permanently blocked")
    _print_registry(registry, json_output=args.json)
    return 0


def _pending_request_banner(request: Any, registry: Any) -> str | None:
    """요청이 만들어진 뒤 pin이 바뀌었으면 그 사실을 먼저 말한다."""

    if registry is None or request.base_pinset_sha256 == registry.pinset_sha256:
        return None
    return (
        "⚠ 요청이 만들어진 이후 pin이 바뀌었습니다(요청 base "
        f"{request.base_pinset_sha256[:12]}... vs 현재 "
        f"{registry.pinset_sha256[:12]}...). 이 요청은 적용되지 않습니다."
    )


def _running_as_root() -> bool:
    """registry는 root `0600`이라 이 판정이 apply-pending의 첫 관문이다.

    `geteuid`가 없는 플랫폼(Windows)에서는 판정하지 않고 통과시킨다 — 그때는 registry
    쓰기 자체가 뒤에서 실패하므로, 여기서 막으면 오해를 부르는 메시지만 남는다.
    """

    geteuid = getattr(os, "geteuid", None)
    return geteuid is None or geteuid() == 0


@contextmanager
def _runtime_pin_mutation_lock(
    *,
    allow_inherited_terminal_block: bool = False,
    allow_pending_pair_recovery: bool = False,
) -> Iterator[None]:
    """모든 runtime pin mutation을 one-shot과 직렬화한다.

    one-shot launcher의 terminal fallback만 검증한 inherited descriptor로 재진입할 수
    있다. 그 밖의 `init`·공개 복사·회전·rollback·block은 별도 SSH/CLI 호출이므로 lock이
    비어 있을 때만 수행한다. 따라서 출력 회수 지연을 실패로 오인해 실행 중 candidate를
    봉인하거나 pair/generation을 바꿀 수 없다. pair+execution durable intent가 남아 있으면
    모든 mutation을 거부한다. 예외는 동일 target을 끝까지 publish하는 recovery뿐이다 —
    ``rotate-pair``와 v6 host의 단일 role ``rotate``/``apply-pending``/``rollback``이
    해당하며, 그 target 대조는 transaction helper가 소유한다.

    ADR-51 C-1: lock 획득은 ``manager_mutation_lock()`` 하나로만 한다. lock 파일이
    없으면 그 경로가 만들어 잡으므로, 종전의 "파일이 없거나 비root라 열 수 없으면 lock
    없이 진행" 분기는 없다. 상속 descriptor의 dev/ino·소유자·``0600``·nlink·재-flock
    검증도 그 경로(``_verified_inherited_global_mutation_lock_fd``)가 한다. 여기 남는
    것은 **어느 명령이 상속을 받을 수 있는가**라는 정책뿐이다.
    """

    if (
        os.environ.get(_INHERITED_GLOBAL_MUTATION_LOCK_FD_ENV, "")
        and not allow_inherited_terminal_block
    ):
        raise DeploymentContractError("runtime pin mutation inherited lock is invalid")
    with manager_mutation_lock():
        if not allow_pending_pair_recovery:
            from kor_travel_docker_manager.services.runtime_pair_rotation import (
                require_no_pending_runtime_pair_rotation,
            )

            require_no_pending_runtime_pair_rotation()
        yield


_ACTOR_LENGTH_LIMIT = 200


def _registry_or_none() -> Any:
    try:
        return load_runtime_pin_registry()
    except DeploymentContractError:
        return None


def _cmd_db_backup_restore_plan(args: argparse.Namespace) -> int:
    """복원 **계획**만 출력한다. 파일도 DB도 컨테이너도 건드리지 않는다.

    복원 자체는 아직 없다. 이것을 먼저 만드는 이유는, 목록에 백업이 보이는 것과 그
    백업으로 실제 복원할 수 있는 것이 다르기 때문이다 — dump가 잘려 있어도, digest가
    어긋나도, live schema가 백업 시점과 달라도 목록은 똑같이 초록색이다.
    """

    try:
        plan = plan_standalone_restore(args.role, backup_filename=args.file)
    except StandaloneBackupError as exc:
        # --json은 어떤 경로에서도 stdout에 JSON만 낸다 — 같은 파일의 `pin show-pending`이
        # 이미 그 계약을 지킨다. 여기서 빈 stdout을 주면 `| jq`가 죽는다.
        if args.json:
            print(
                json.dumps(
                    {"status": "unavailable", "detail": _scrubbed_message(exc)}, ensure_ascii=False
                )
            )
        _print_scrubbed_error(exc)
        # "복원할 백업이 없다"는 도구 오류가 아니라 판정 결과다 — exit 1로 낸다.
        # 문구가 아니라 타입으로 판정한다(문구를 다듬으면 판정이 조용히 어긋나는
        # 문자열 매칭을 대체).
        return 1 if isinstance(exc, StandaloneBackupNotFoundError) else 2
    if args.json:
        print(json.dumps(plan.to_json(), ensure_ascii=False, indent=2))
    else:
        manifest = plan.manifest
        print(f"대상      {plan.role} · {plan.backup_filename}")
        print(f"파일      {plan.dump_path}")
        print(f"크기      {manifest.byte_size} bytes (manifest 기준)")
        print(f"sha256    {manifest.sha256}")
        if plan.observed_sha256 is not None:
            match = "일치" if plan.observed_sha256 == manifest.sha256 else "불일치"
            print(f"실측      {plan.observed_sha256} ({match})")
        print(f"백업 시점 schema  {manifest.alembic_head or '알 수 없음'}")
        print(f"현재 schema       {plan.live_alembic_head or '알 수 없음'}")
        if plan.containers:
            print(f"영향 컨테이너     {', '.join(plan.containers)}")
        print()
        for finding in plan.findings:
            marker = "차단" if finding.blocking else "참고"
            print(f"  [{marker}] {finding.text}")
        print()
        advisories = [f for f in plan.findings if not f.blocking and f.code != "OK"]
        if plan.restorable and advisories:
            # 차단은 아니지만 "그냥 괜찮다"고 끝내면 바로 위에 적은 schema 되돌림 경고를
            # 마지막 문장이 지워 버린다.
            print(
                "무결성은 확인됐지만 위 [참고] 항목을 읽고 판단해야 합니다. "
                "'db-backup rehearse-restore'로 scratch DB 복원을 검증할 수 있습니다."
            )
        elif plan.restorable:
            print(
                "이 백업은 복원 가능한 상태로 보입니다. "
                "'db-backup rehearse-restore'로 scratch DB 복원을 검증할 수 있습니다."
            )
        else:
            print("이 백업으로는 복원하면 안 됩니다.")
    # 차단 요인이 있으면 비정상 종료로 알린다 — 스크립트에서 게이트로 쓸 수 있다.
    return 0 if plan.restorable else 1


def _cmd_db_backup_rehearse_restore(args: argparse.Namespace) -> int:
    """백업을 scratch DB에 실제로 복원해 검증한다. 운영 DB는 절대 건드리지 않는다.

    실제 role DB로 덮어쓰는 파괴적 복원은 아직 없다 — 그 결정은 오너가 이미 로드맵
    뒤로 미뤄 두었다(docs/general-mgmt-audit.md GM-07 검증 노트). 여기서 증명하는
    것은 "이 백업이 실제로 복원 가능하다"는 사실뿐이다.
    """

    try:
        outcome = rehearse_standalone_restore(
            args.role, backup_filename=args.file, timeout=args.timeout
        )
    except StandaloneBackupError as exc:
        if args.json:
            print(
                json.dumps(
                    {"status": "unavailable", "detail": _scrubbed_message(exc)}, ensure_ascii=False
                )
            )
        _print_scrubbed_error(exc)
        return 1 if isinstance(exc, StandaloneBackupNotFoundError) else 2
    if args.json:
        print(json.dumps(outcome.to_json(), ensure_ascii=False, indent=2))
    else:
        print(f"대상      {outcome.role} · {outcome.backup_filename}")
        if not outcome.attempted:
            print("리허설을 시도하지 않았습니다 — 복원 계획에 차단 사유가 있습니다.")
        else:
            print(f"scratch DB  {outcome.scratch_database} (검증 후 삭제됨)")
            print(f"pg_restore  {'성공' if outcome.restore_succeeded else '실패'}")
            if outcome.restored_alembic_head is not None:
                print(f"복원된 schema  {outcome.restored_alembic_head}")
            if outcome.restored_db_size_bytes is not None:
                print(f"복원된 크기    {outcome.restored_db_size_bytes} bytes")
            if outcome.duration_sec is not None:
                print(f"소요 시간      {outcome.duration_sec}s")
        print()
        for finding in outcome.findings:
            marker = "차단" if finding.blocking else "참고"
            print(f"  [{marker}] {finding.text}")
        print()
        if outcome.verified:
            print("이 백업은 scratch DB 복원으로 검증됐습니다.")
        else:
            print("이 백업은 복원 가능함이 아직 증명되지 않았습니다.")
    return 0 if outcome.verified else 1


def _cmd_offbox_sync_run(args: argparse.Namespace) -> int:
    """설정된 원격 호스트로 백업과 pin registry 보존본을 옮기고 원격에서 재검증한다.

    pin registry 파일은 root `0600`이라 이 명령은 root 실행을 요구한다.
    """

    if not _running_as_root():
        print("offbox-sync run requires root (pin registry is root-owned 0600)", file=sys.stderr)
        return 2
    try:
        outcome = sync_backups_offbox(
            include_pin_registry=not args.skip_pin_registry, timeout=args.timeout
        )
    except OffboxSyncError as exc:
        if args.json:
            print(json.dumps({"status": "failed", "detail": _scrubbed_message(exc)}, ensure_ascii=False))
        _print_scrubbed_error(exc)
        return 1 if isinstance(exc, OffboxSyncNotConfiguredError) else 2
    if args.json:
        print(json.dumps(outcome.to_json(), ensure_ascii=False, indent=2))
    else:
        print(f"대상 호스트  {outcome.destination_host}")
        for target in outcome.targets:
            status = "검증됨" if target.verified else ("전송됨" if target.synced else "실패")
            print(f"  [{status}] {target.label}: {target.detail}")
        print()
        if outcome.all_verified:
            print("모든 대상이 원격에서 sha256sum -c로 재검증됐습니다.")
        else:
            print("일부 대상이 전송·검증되지 않았습니다 — 위 목록을 확인하세요.")
    return 0 if outcome.all_verified else 1


def _cmd_offbox_sync_status(args: argparse.Namespace) -> int:
    """마지막 `offbox-sync run` 결과를 읽기만 한다(root 불필요, 상태 파일은 0644)."""

    status = read_offbox_sync_status()
    if status is None:
        if args.json:
            print(json.dumps({"status": "never_run"}, ensure_ascii=False))
        else:
            print("off-box 동기화를 아직 실행한 적이 없습니다.")
        return 1
    if args.json:
        print(json.dumps(status, ensure_ascii=False, indent=2))
    else:
        print(f"마지막 실행  {status.get('started_at_unix')} (unix)")
        print(f"대상 호스트  {status.get('destination_host')}")
        print(f"전체 검증됨  {status.get('all_verified')}")
        for target in status.get("targets", []):
            print(f"  {target.get('label')}: verified={target.get('verified')}")
    return 0 if status.get("all_verified") else 1


def _cmd_pin_show_pending(args: argparse.Namespace) -> int:
    try:
        request = read_runtime_pin_request()
    except DeploymentContractError as exc:
        if args.json:
            # --json은 어떤 경로에서도 stdout에 JSON만 낸다 — 스크립트가 파싱한다.
            print(json.dumps({"status": "unreadable", "detail": _scrubbed_message(exc)}, ensure_ascii=False))
        _print_scrubbed_error(exc)
        print(
            "손상된 요청 파일은 'ktdctl pin clear-pending --force --confirm'으로 지웁니다.",
            file=sys.stderr,
        )
        return 2
    if request is None:
        if args.json:
            print(json.dumps({"status": "absent"}, ensure_ascii=False))
        else:
            print("대기 중인 회전 요청이 없습니다.")
        return 1
    registry = _registry_or_none()
    stale = registry is not None and request.base_pinset_sha256 != registry.pinset_sha256
    if args.json:
        # staleness는 사람 화면에만 있던 정보였다. 스크립트도 같은 판정을 볼 수 있어야
        # base 대조를 각자 다시 구현하지 않는다.
        print(
            json.dumps(
                {"status": "stale" if stale else "pending", **request.to_payload()},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    banner = _pending_request_banner(request, registry)
    if banner:
        print(banner)
        print()
    print(f"요청 id   {request.request_id}")
    print(f"대상      {request.role}")
    print(f"revision  {request.revision}")
    print(f"요청자    {request.requested_by} ({request.requested_at})")
    print(f"사유      {request.reason}")
    print(f"적용 후   pinset {request.prospective_pinset_sha256}")
    print(f"파일      {runtime_pin_request_path()}")
    print()
    print(f"적용: ktdctl pin apply-pending --expect-revision {request.revision} --confirm")
    return 0


def _applied_actor(request: Any) -> str:
    """누가 요청하고 누가 적용했는지를 한 줄에 함께 남긴다.

    길이가 넘치면 **적용자 쪽이 아니라 요청자 문자열**을 줄인다. 뒤에서 자르면 적용자만
    남고 "누가 제안했는가"가 통째로 사라진다.
    """

    applier = _pin_actor().replace("\n", " ").replace("\r", " ")
    requester = request.requested_by.replace("\n", " ").replace("\r", " ")
    budget = _ACTOR_LENGTH_LIMIT - len(applier) - len("<-")
    if budget < 1:
        return applier[:_ACTOR_LENGTH_LIMIT]
    return f"{applier}<-{requester[:budget]}"


def _applied_reason(request: Any) -> str:
    """사유와 출처를 함께 남기되, 넘치면 **사유 쪽을** 줄인다.

    요청 사유는 최대 500자이고 registry의 reason 상한도 500자라, 그냥 이어 붙인 뒤
    뒤를 자르면 요청 id·요청자·시각이 통째로 잘려 나간다. 그러면 registry 이력에서
    이 회전이 어느 요청에서 왔는지 되짚을 수 없다 — 2-step의 감사 가치가 사라진다.
    """

    provenance = (
        f" (UI 요청 {request.request_id}, 요청자 {request.requested_by}, "
        f"요청 시각 {request.requested_at})"
    ).replace("\n", " ").replace("\r", " ")
    budget = MAX_REASON_LENGTH - len(provenance)
    reason = request.reason.replace("\n", " ").replace("\r", " ")
    if budget < 1:
        return provenance[:MAX_REASON_LENGTH]
    if len(reason) > budget:
        reason = f"{reason[: max(budget - 1, 0)]}…"
    return f"{reason}{provenance}"


def _cmd_pin_apply_pending(args: argparse.Namespace) -> int:
    """대기 요청의 read·검증·회전·정리를 하나의 mutation lock으로 감싼다."""

    if not args.confirm:
        print("pin apply-pending requires --confirm (no file was written)", file=sys.stderr)
        return 2
    if not _running_as_root():
        print(
            "pin apply-pending requires root execution (the registry is root-owned 0600)",
            file=sys.stderr,
        )
        return 2
    if not args.expect_revision and not args.any_revision:
        print(
            "pin apply-pending requires --expect-revision <40-hex> (or --any-revision to "
            "apply whatever is pending); run 'ktdctl pin show-pending' first",
            file=sys.stderr,
        )
        return 2
    try:
        # request/base/prospective 검증과 요청 파일 정리까지 같은 경계 안에 둔다.
        # lock 밖에서 읽으면 다른 회전 직후 stale 요청을 새 pair에 적용할 수 있다.
        # 직전 apply가 v5/v6 사이에서 중단됐다면 같은 target의 재개를 허용해야 하므로
        # pending intent recovery를 연다 — target 대조는 transaction helper가 소유한다.
        with _runtime_pin_mutation_lock(allow_pending_pair_recovery=True):
            return _cmd_pin_apply_pending_locked(args)
    except DeploymentContractError as exc:
        _print_pin_registry_failure(exc, json_output=args.json)
        return 2


def _cmd_pin_apply_pending_locked(args: argparse.Namespace) -> int:
    """UI가 남긴 요청을 root 권한으로 적용한다.

    요청에서 취하는 것은 role과 40-hex revision, 표시용 문자열뿐이다. canonical URL과
    digest, 차단 목록은 전부 코드와 root registry에서 다시 만든다.
    """

    if not args.confirm:
        print("pin apply-pending requires --confirm (no file was written)", file=sys.stderr)
        return 2
    # registry 쓰기와 backend 소유 요청 파일 삭제를 함께 하므로, 권한 부족을 절반쯤
    # 진행한 뒤에 알게 되면 안 된다.
    if not _running_as_root():
        print(
            "pin apply-pending requires root execution (the registry is root-owned 0600)",
            file=sys.stderr,
        )
        return 2
    # revision을 명시하지 않으면 "파일에 들어 있는 것"을 그대로 적용하게 된다. 그 사이
    # 요청이 바뀌었을 수 있으므로, 무엇을 고정하는지 손으로 적었거나 적지 않기로
    # 명시했을 때만 진행한다.
    if not args.expect_revision and not args.any_revision:
        print(
            "pin apply-pending requires --expect-revision <40-hex> (or --any-revision to "
            "apply whatever is pending); run 'ktdctl pin show-pending' first",
            file=sys.stderr,
        )
        return 2
    try:
        request = read_runtime_pin_request()
    except DeploymentContractError as exc:
        _print_pin_command_failure(str(exc), json_output=args.json)
        print(
            "손상된 요청 파일은 'ktdctl pin clear-pending --force --confirm'으로 지웁니다.",
            file=sys.stderr,
        )
        return 2
    if request is None:
        # show-pending과 같은 "absent" 어휘를 쓴다 — 실패가 아니라 상태 보고다.
        if args.json:
            print(json.dumps({"status": "absent"}, ensure_ascii=False))
        else:
            print("대기 중인 회전 요청이 없습니다.")
        return 1
    try:
        registry = load_runtime_pin_registry()
    except DeploymentContractError as exc:
        _print_pin_registry_failure(exc, json_output=args.json)
        return 2

    if args.expect_revision and args.expect_revision != request.revision:
        _print_pin_command_failure(
            "pending request revision does not match --expect-revision",
            json_output=args.json,
        )
        return 2

    # 직전 apply가 v5 write와 v6 write 사이에서 중단됐다면 registry는 이미 회전 후
    # 상태다 — base/prospective/no-change 검증은 회전 전 상태를 전제하므로 재개
    # 경로에서는 건너뛴다. 단 **그 intent가 이 요청의 것인지**는 반드시 확인한다.
    # 그러지 않으면 운영자의 pair 회전이 v5 write 뒤 crash한 상태에서 남아 있던
    # 무관한 단일 role 요청을 apply-pending이 "적용됨"으로 소비하고, 실제로는 요청이
    # 선언하지 않은 pair 결과를 그 요청에 귀속시킨다.
    pending_rotation = load_pending_runtime_pair_rotation()
    if pending_rotation is not None:
        if pending_rotation.pin_registry.pinset_sha256 != request.prospective_pinset_sha256:
            _print_pin_command_failure(
                "대기 중인 transaction이 이 요청과 다른 pinset을 향합니다"
                f"(intent {pending_rotation.pin_registry.pinset_sha256[:12]}... vs 요청 "
                f"{request.prospective_pinset_sha256[:12]}...). "
                "먼저 해당 transaction을 같은 명령으로 재개해 완료한 뒤 이 요청을 처리하세요.",
                json_output=args.json,
            )
            return 2
    else:
        if request.base_pinset_sha256 != registry.pinset_sha256:
            # 자동으로 지우지 않는다 — 무엇이 버려지는지 운영자가 보고 결정해야 한다.
            _print_pin_command_failure(
                "요청이 만들어진 이후 pin이 바뀌었습니다(요청 base "
                f"{request.base_pinset_sha256[:12]}... vs 현재 "
                f"{registry.pinset_sha256[:12]}...). UI에서 취소 후 다시 요청하거나 "
                f'"ktdctl pin clear-pending --request-id {request.request_id} --confirm"'
                "으로 지우세요.",
                json_output=args.json,
            )
            return 2

        expected = prospective_pinset_sha256(
            release_version=registry.release_version,
            map_revision=(
                request.revision if request.role == "map" else registry.map_revision
            ),
            pinvi_revision=(
                request.revision if request.role == "pinvi" else registry.pinvi_revision
            ),
        )
        if expected != request.prospective_pinset_sha256:
            _print_pin_command_failure(
                "request digest does not match the canonical recomputation",
                json_output=args.json,
            )
            return 2
        if registry.is_blocked_pinset(expected):
            _print_pin_command_failure(
                "this request targets a permanently blocked pinset", json_output=args.json
            )
            return 2
        if expected == registry.pinset_sha256:
            _print_pin_command_failure(
                "this request would not change any revision", json_output=args.json
            )
            return 2

    try:
        updated = _rotate_single_role_source(
            role=request.role,
            revision=request.revision,
            reason=_applied_reason(request),
            rotated_by=_applied_actor(request),
            block_previous=args.block_previous,
        )
    except DeploymentContractError as exc:
        _print_pin_command_failure(str(exc), json_output=args.json)
        print("(요청은 그대로 남아 있습니다)", file=sys.stderr)
        if "pair rotation" in str(exc):
            # 단일 role 요청으로는 해소되지 않는 상태다. 실제 해소 명령을 준다.
            print(
                "해소: ktdctl pin rotate-pair --map-revision <40-hex> "
                '--pinvi-revision <40-hex> --reason "<사유>" --confirm',
                file=sys.stderr,
            )
        return 2
    except OSError as exc:
        # v5/v6 transaction 도중의 I/O 실패다. 요청과 durable intent가 모두 남으므로
        # 같은 apply-pending 재실행이 미완 transaction을 재개하고 요청을 정리한다.
        _print_rotation_write_failure(exc, json_output=args.json)
        print("(요청은 그대로 남아 있습니다)", file=sys.stderr)
        return 2

    # 여기서부터 registry는 이미 바뀌었다. 남은 실패는 전부 "적용됐으나 정리 미완"이며
    # exit 3으로 구분한다 — 1(할 일 없음)과 같은 코드를 쓰면 스크립트가 "적용 안 됨"으로
    # 오해하고, terminal 규약 때문에 그 오해가 pinset 하나를 태운다.
    def _applied(message: str | None = None) -> int:
        if message:
            print(message, file=sys.stderr)
        if not args.json:
            print(
                f"applied pending rotation for {request.role}; "
                f"new pinset {updated.pinset_sha256}"
            )
        _print_registry(updated, json_output=args.json)
        return 3 if message else 0

    try:
        cleared = clear_runtime_pin_request(expect_request_id=request.request_id)
    except (OSError, DeploymentContractError) as exc:
        return _applied(
            "회전은 적용됐으나 요청 파일을 지우지 못했습니다 — 수동으로 삭제하세요: "
            f"{runtime_pin_request_path()} ({exc})"
        )
    if not cleared:
        return _applied(
            "회전은 적용됐지만 요청 파일의 id가 그 사이 달라져 지우지 않았습니다"
            "(취소되었거나 새 요청으로 교체됐습니다): "
            f"{runtime_pin_request_path()}"
        )
    return _applied()


def _cmd_pin_clear_pending(args: argparse.Namespace) -> int:
    if not args.confirm:
        print("pin clear-pending requires --confirm (no file was written)", file=sys.stderr)
        return 2
    if args.force:
        # 읽을 수 없는 파일은 id를 알 수 없어 id 대조 삭제로는 영원히 지울 수 없고,
        # 파일이 있으니 새 요청도 받을 수 없다 — 회전 요청 경로 전체가 잠긴다.
        try:
            discarded = discard_unreadable_runtime_pin_request()
        except DeploymentContractError as exc:
            _print_scrubbed_error(exc)
            return 2
        if discarded is None:
            print("지울 손상된 요청 파일이 없습니다.", file=sys.stderr)
            return 1
        print(f"discarded an unreadable pending request file: {discarded}")
        return 0
    if not args.request_id:
        print(
            "pin clear-pending requires --request-id <id> (or --force for an unreadable file)",
            file=sys.stderr,
        )
        return 2
    try:
        cleared = clear_runtime_pin_request(expect_request_id=args.request_id)
    except DeploymentContractError as exc:
        _print_scrubbed_error(exc)
        print(
            "손상된 요청 파일은 '--force --confirm'으로 지웁니다.",
            file=sys.stderr,
        )
        return 2
    if not cleared:
        print("그 id의 대기 중인 요청이 없습니다.", file=sys.stderr)
        return 1
    print(f"discarded pending rotation request {args.request_id}")
    return 0


def _cmd_pin_rollback(args: argparse.Namespace) -> int:
    if not args.confirm:
        print("pin rollback requires --confirm (no file was written)", file=sys.stderr)
        return 2
    try:
        with _runtime_pin_mutation_lock(allow_pending_pair_recovery=True):
            if load_pending_runtime_pair_rotation() is not None or _uses_execution_registry():
                # v6 host의 rollback은 execution과 함께 기록한다. v5만 앞서간 stale
                # 상태의 치유형 원복에서는 helper가 execution을 그대로 보존한다.
                registry = rollback_with_execution(
                    pinset_sha256=args.to,
                    manager_source_revision=trusted_manager_source_revision(),
                    reason=args.reason,
                    rotated_by=_pin_actor(),
                )
            else:
                registry = rollback_runtime_pin(
                    pinset_sha256=args.to,
                    rotated_by=_pin_actor(),
                    reason=args.reason,
                )
    except DeploymentContractError as exc:
        _print_pin_registry_failure(exc, json_output=args.json)
        return 2
    except OSError as exc:
        _print_rotation_write_failure(exc, json_output=args.json)
        return 2
    print(f"rolled back to pinset {registry.pinset_sha256}")
    _print_registry(registry, json_output=args.json)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ktdctl",
        description="Kor Travel 개발 인프라 Docker 관리 CLI",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    from kor_travel_docker_manager.service_release_cli import add_service_release_parser

    add_service_release_parser(subparsers)

    from kor_travel_docker_manager.ops_console_cli import add_ops_console_parsers

    add_ops_console_parsers(subparsers)

    from kor_travel_docker_manager.admin_access_cli import add_admin_access_parser

    add_admin_access_parser(subparsers)

    targets = subparsers.add_parser(
        "targets", help="관리 target 목록을 조회하거나 config를 검증합니다."
    )
    targets_subparsers = targets.add_subparsers(dest="targets_action", required=True)

    targets_list = targets_subparsers.add_parser("list", help="관리 target 목록을 출력합니다.")
    targets_list.add_argument("--json", action="store_true", help="JSON으로 출력합니다.")
    targets_list.set_defaults(func=_cmd_targets_list)

    targets_validate = targets_subparsers.add_parser(
        "validate",
        help="config/docker-targets.yml의 참조 무결성을 재기동 전에 미리 검증합니다.",
    )
    targets_validate.add_argument(
        "--json", action="store_true", help="호스트와 target 배치를 JSON으로 출력합니다."
    )
    targets_validate.add_argument(
        "--check-coordinates",
        action="store_true",
        help=(
            "외부 프로젝트의 working_dir·config_files가 이 호스트에 실재하는지 함께 "
            "확인합니다. 형제 저장소가 있는 배포 호스트에서만 의미가 있습니다."
        ),
    )
    targets_validate.set_defaults(func=_cmd_targets_validate)

    status = subparsers.add_parser("status", help="target의 docker compose 상태를 출력합니다.")
    status.add_argument("target", nargs="?", default="all")
    status.add_argument(
        "--json", action="store_true", help="실행 결과 metadata를 JSON으로 출력합니다."
    )
    status.set_defaults(func=_cmd_status)

    ensure = subparsers.add_parser("ensure", help="target 의존 Docker 서비스를 실행합니다.")
    ensure.add_argument("target")
    ensure.add_argument(
        "--build", action="store_true", help="docker compose up에 --build를 전달합니다."
    )
    ensure.add_argument(
        "--recreate", action="store_true", help="docker compose up에 --force-recreate를 전달합니다."
    )
    ensure.add_argument(
        "--stream", action="store_true", help="docker compose 출력을 실시간으로 표시합니다."
    )
    ensure.add_argument(
        "--json", action="store_true", help="실행 결과 metadata를 JSON으로 출력합니다."
    )
    ensure.set_defaults(func=_cmd_ensure)

    logs = subparsers.add_parser("logs", help="target 또는 compose service 로그를 출력합니다.")
    logs.add_argument("name")
    logs.add_argument("--follow", "-f", action="store_true", help="로그를 계속 따라갑니다.")
    logs.add_argument("--tail", type=int, default=100, help="마지막 N줄을 출력합니다.")
    logs.add_argument(
        "--json", action="store_true", help="실행 결과 metadata를 JSON으로 출력합니다."
    )
    logs.set_defaults(func=_cmd_logs)

    action = subparsers.add_parser(
        "action", help="관리 컨테이너에 start/stop/restart를 실행합니다."
    )
    action.add_argument("container")
    action.add_argument("action", choices=["start", "stop", "restart"])
    action.add_argument("--json", action="store_true", help="JSON으로 출력합니다.")
    action.set_defaults(func=_cmd_action)

    inspect = subparsers.add_parser("inspect", help="관리 컨테이너 상세 정보를 출력합니다.")
    inspect.add_argument("container")
    inspect.add_argument("--json", action="store_true", help="JSON으로 출력합니다.")
    inspect.set_defaults(func=_cmd_inspect)

    pinvi_pair = subparsers.add_parser(
        "pinvi-pair",
        help="Map·PinVi seven-service runtime을 candidate-first로 재구축합니다.",
    )
    pair_subparsers = pinvi_pair.add_subparsers(dest="pair_action", required=True)
    pair_rebuild = pair_subparsers.add_parser(
        "rebuild-pinned",
        help=(
            "고정 pair를 마이그레이션 전진으로 배포합니다(DB 보존). "
            "--restart만 세 DB를 지우고 다시 만듭니다."
        ),
    )
    pair_rebuild.add_argument(
        "--confirm",
        action="store_true",
        help="배포(와 --restart면 DB 재생성)를 확인합니다.",
    )
    pair_rebuild.add_argument(
        "--restart",
        action="store_true",
        help="Map·Dagster·PinVi DB를 지우고 빈 DB에서 다시 만듭니다(유일한 파괴 경로).",
    )
    pair_rebuild.add_argument(
        "--adopt-live-databases",
        action="store_true",
        help=(
            "지난 배포 뒤 DB가 비파괴로 바뀌었을 때(예: 백업 복원) 지금 DB를 지우지 않고 "
            "새 기준으로 받아들입니다."
        ),
    )
    pair_rebuild.add_argument(
        "--reason",
        help=(
            "--restart 또는 --adopt-live-databases의 사유(한 줄, 200자 이하). "
            "배포 상태에 기록됩니다."
        ),
    )
    pair_rebuild.add_argument(
        "--json",
        action="store_true",
        help="secret-free 실행 결과 metadata를 JSON으로 출력합니다.",
    )
    pair_rebuild.add_argument(
        "--prebuilt-only",
        action="store_true",
        help="운영 호스트에서 빌드하지 않고 준비된 이미지로만 배포합니다.",
    )
    pair_rebuild.add_argument(
        "--accept-no-rollback",
        metavar="REASON",
        help=(
            "새 PinVi가 선언한 이전 버전이 떠 있는 것과 달라도 배포합니다. rollback-pinvi로 되돌릴 수 "
            "없습니다. 사유(한 줄, 200자 이하)는 state root의 pinvi-no-rollback.jsonl에 그대로 남으니 비밀을 적지 않습니다."
        ),
    )
    pair_rebuild.set_defaults(func=_cmd_pinvi_pair)
    pair_rollback = pair_subparsers.add_parser(
        "rollback-pinvi",
        help=(
            "마지막 재구축의 PinVi를 바로 앞에 떠 있던 이미지로 되돌립니다(DB 유지). "
            "새 이미지가 그 버전과의 호환을 선언했을 때만 합니다."
        ),
    )
    pair_rollback.add_argument("--dry-run", action="store_true", help="되돌릴 수 있는지만 봅니다.")
    pair_rollback.add_argument("--confirm", action="store_true", help="API·웹·ETL을 함께 되돌립니다.")
    pair_rollback.add_argument("--json", action="store_true", help="JSON으로 출력합니다.")
    pair_rollback.set_defaults(func=_cmd_pinvi_rollback)

    instance_config = subparsers.add_parser(
        "dagster-instance-config", help="호스트 공용 Dagster instance 정본을 조회·준비합니다."
    )
    instance_actions = instance_config.add_subparsers(dest="instance_action", required=True)
    for action_name in ("show", "prepare"):
        instance_action = instance_actions.add_parser(action_name)
        instance_action.add_argument("--json", action="store_true", required=True)
        instance_action.set_defaults(func=_cmd_dagster_instance_config)

    dagster_plane = subparsers.add_parser(
        "dagster-plane",
        help="공용 Dagster 제어 평면(daemon·webserver)을 다룹니다.",
    )
    plane_subparsers = dagster_plane.add_subparsers(dest="plane_action", required=True)
    plane_converge = plane_subparsers.add_parser(
        "converge",
        help=(
            "설치된 release의 render와 다른 공용 daemon·webserver만 다시 만듭니다 "
            "(pinned 재구축과 같은 lock·환경 계약, 다른 서비스는 건드리지 않습니다)."
        ),
    )
    plane_converge.add_argument(
        "--dry-run",
        action="store_true",
        help="무엇이 다른지(서비스별 digest 등)만 보고하고 아무것도 바꾸지 않습니다.",
    )
    plane_converge.add_argument(
        "--confirm",
        action="store_true",
        help="다른 plane 서비스를 다시 만들고 healthy를 기다립니다.",
    )
    plane_converge.add_argument(
        "--json",
        action="store_true",
        help="secret-free 결과를 JSON으로 출력합니다.",
    )
    plane_converge.set_defaults(func=_cmd_dagster_plane_converge)

    compose_boundary = subparsers.add_parser(
        "compose-boundary",
        help="single-file Compose 경계에서 Concierge runtime을 검증·재생성합니다.",
    )
    compose_boundary_subparsers = compose_boundary.add_subparsers(
        dest="compose_boundary_action", required=True
    )
    activate_concierge = compose_boundary_subparsers.add_parser(
        "activate-concierge",
        help="root .env의 Concierge 이미지로 canonical Concierge만 검증·재생성합니다(배포·rollback).",
    )
    activate_concierge.add_argument(
        "--confirm",
        action="store_true",
        help="API/MCP/Dagster code server/UI를 canonical single-file source로 재생성함을 확인합니다.",
    )
    activate_concierge.set_defaults(func=_cmd_activate_canonical_concierge)

    source_status = subparsers.add_parser(
        "source-status",
        help="배포 provenance(설치 기록·작업 사본·실행 중 이미지·계약)를 조회합니다.",
    )
    source_status.add_argument(
        "--refresh", action="store_true", help="TTL 캐시를 무시하고 다시 관측합니다."
    )
    source_status.add_argument("--json", action="store_true")
    source_status.set_defaults(func=_cmd_source_status)

    pin = subparsers.add_parser(
        "pin",
        help="Map·PinVi pinned revision registry를 조회/검증/회전합니다.",
    )
    pin_subparsers = pin.add_subparsers(dest="pin_action", required=True)

    pin_init = pin_subparsers.add_parser(
        "init", help="호스트의 runtime pin registry를 최초 1회 생성합니다."
    )
    pin_init.add_argument(
        "--seed",
        default=str(packaged_seed_path()),
        help="부트스트랩 원본 seed 경로. 기본값은 설치본의 config/runtime-pins.seed.json입니다.",
    )
    pin_init.add_argument("--reason", default="host bootstrap", help="생성 사유입니다.")
    pin_init.add_argument("--confirm", action="store_true", help="파일 생성을 확인합니다.")
    pin_init.add_argument("--force", action="store_true", help="기존 registry를 재시딩합니다.")
    pin_init.add_argument("--json", action="store_true")
    pin_init.set_defaults(func=_cmd_pin_init)

    pin_show = pin_subparsers.add_parser(
        "show", help="현재 pin·digest·회전 메타·차단 목록을 출력합니다."
    )
    pin_show.add_argument("--json", action="store_true")
    pin_show.set_defaults(func=_cmd_pin_show)

    pin_verify = pin_subparsers.add_parser(
        "verify", help="digest 재계산·canonical URL·공개 사본 정합을 점검합니다."
    )
    pin_verify.add_argument("--json", action="store_true")
    pin_verify.set_defaults(func=_cmd_pin_verify)

    pin_migrate_execution = pin_subparsers.add_parser(
        "migrate-execution-v6",
        help="v5 source pin을 보존하고 trusted Manager-aware execution registry를 생성합니다.",
    )
    pin_migrate_execution.add_argument("--reason", required=True)
    pin_migrate_execution.add_argument("--confirm", action="store_true")
    pin_migrate_execution.add_argument("--json", action="store_true")
    pin_migrate_execution.set_defaults(func=_cmd_pin_migrate_execution)

    pin_rebind_execution = pin_subparsers.add_parser(
        "rebind-execution",
        help="현재 execution을 새 trusted Manager release로 재결박합니다.",
    )
    pin_rebind_execution.add_argument("--expected-manager-revision", required=True)
    pin_rebind_execution.add_argument("--reason", required=True)
    pin_rebind_execution.add_argument("--confirm", action="store_true")
    pin_rebind_execution.add_argument("--json", action="store_true")
    pin_rebind_execution.set_defaults(func=_cmd_pin_rebind_execution)

    pin_show_execution = pin_subparsers.add_parser(
        "show-execution", help="현재 Manager-aware execution binding을 읽기 전용으로 출력합니다."
    )
    pin_show_execution.add_argument("--json", action="store_true")
    pin_show_execution.set_defaults(func=_cmd_pin_show_execution)

    pin_block_execution = pin_subparsers.add_parser(
        "block-execution", help="현재 trusted runtime execution을 terminal 처리합니다."
    )
    pin_block_execution.add_argument("--reason", required=True)
    pin_block_execution.add_argument(
        "--phase",
        default=None,
        help=(
            "실패 phase로 scoped 차단 기록을 남깁니다(보정 후 재실행 가능). "
            "생략하면 무조건 차단(terminal)입니다."
        ),
    )
    pin_block_execution.add_argument("--confirm", action="store_true")
    pin_block_execution.add_argument("--json", action="store_true")
    pin_block_execution.set_defaults(func=_cmd_pin_block_execution)

    pin_rotate = pin_subparsers.add_parser(
        "rotate", help="한 role의 revision을 교체하고 digest를 자동 계산합니다."
    )
    # GM-18: pinned pair role의 정본은 pinned_runtime_release.RUNTIME_SOURCE_ROLES다
    # (pair 구조 자체는 ADR-40으로 동결돼 있어 role 추가는 이 choices 하나로 끝나는
    # 일이 아니지만, 적어도 이 목록이 정본과 따로 노는 두 번째 리터럴이 되는 것은 막는다).
    pin_rotate.add_argument("--role", required=True, choices=list(RUNTIME_SOURCE_ROLES))
    pin_rotate.add_argument("--revision", required=True, help="40-hex commit SHA입니다.")
    pin_rotate.add_argument(
        "--reason",
        required=True,
        help="회전 사유(감사 기록 필수). world-readable 공개 사본에 그대로 기록되므로 비밀을 적지 않습니다.",
    )
    pin_rotate.add_argument(
        "--block-previous",
        action="store_true",
        help="직전 pinset을 terminal로 등재해 재시도를 영구 차단합니다.",
    )
    pin_rotate.add_argument("--confirm", action="store_true")
    pin_rotate.add_argument("--json", action="store_true")
    pin_rotate.set_defaults(func=_cmd_pin_rotate)

    pin_rotate_pair = pin_subparsers.add_parser(
        "rotate-pair",
        allow_abbrev=False,
        help="Map·PinVi revision을 intermediate pinset 없이 원자적으로 회전합니다.",
    )
    pin_rotate_pair.add_argument(
        "--expect-current", action=_Once,
        metavar="EXECUTION:DEPLOYMENT",
        help="잠금 안에서 현재 실행과 승인된 deploy-status.json의 SHA-256을 대조합니다.",
    )
    pin_rotate_pair.add_argument("--map-revision", action=_Once, required=True, help="Map 40-hex commit SHA입니다.")
    pin_rotate_pair.add_argument(
        "--pinvi-revision", action=_Once, required=True, help="PinVi 40-hex commit SHA입니다."
    )
    pin_rotate_pair.add_argument(
        "--reason", action=_Once,
        required=True,
        help="회전 사유(감사 기록 필수). world-readable 공개 사본에 그대로 기록되므로 비밀을 적지 않습니다.",
    )
    pin_rotate_pair.add_argument(
        "--block-previous",
        action="store_true",
        help="직전 pinset을 terminal로 등재해 재시도를 영구 차단합니다.",
    )
    pin_rotate_pair.add_argument("--confirm", action="store_true")
    pin_rotate_pair.add_argument("--json", action="store_true")
    pin_rotate_pair.set_defaults(func=_cmd_pin_rotate_pair)

    pin_block = pin_subparsers.add_parser(
        "block", help="terminal 판정 pinset을 영구 차단 목록에 등재합니다."
    )
    pin_block.add_argument("pinset", help="차단할 pinset sha256입니다.")
    pin_block.add_argument("--reason", required=True)
    pin_block.add_argument("--map-revision", dest="map_revision")
    pin_block.add_argument("--pinvi-revision", dest="pinvi_revision")
    pin_block.add_argument("--phase", help="이 phase의 journal에서만 차단합니다.")
    pin_block.add_argument("--confirm", action="store_true")
    pin_block.add_argument("--json", action="store_true")
    pin_block.set_defaults(func=_cmd_pin_block)

    pin_rollback = pin_subparsers.add_parser(
        "rollback", help="보존된 이전 registry로 원복합니다(차단 pinset은 거부)."
    )
    pin_rollback.add_argument("--to", required=True, help="원복할 pinset sha256입니다.")
    pin_rollback.add_argument("--reason", required=True)
    pin_rollback.add_argument("--confirm", action="store_true")
    pin_rollback.add_argument("--json", action="store_true")
    pin_rollback.set_defaults(func=_cmd_pin_rollback)

    pin_apply = pin_subparsers.add_parser(
        "apply-pending", help="UI가 기록한 회전 요청을 root 권한으로 적용합니다."
    )
    pin_apply.add_argument(
        "--expect-revision", help="이 revision을 가리키는 요청이 아니면 적용하지 않습니다."
    )
    pin_apply.add_argument(
        "--any-revision",
        action="store_true",
        help="대기 중인 요청의 revision을 확인하지 않고 그대로 적용합니다.",
    )
    pin_apply.add_argument(
        "--block-previous",
        action="store_true",
        help="직전 pinset을 terminal로 등재해 재시도를 영구 차단합니다.",
    )
    pin_apply.add_argument("--confirm", action="store_true")
    pin_apply.add_argument("--json", action="store_true")
    pin_apply.set_defaults(func=_cmd_pin_apply_pending)

    pin_show_pending = pin_subparsers.add_parser(
        "show-pending", help="대기 중인 회전 요청을 출력합니다(읽기 전용)."
    )
    pin_show_pending.add_argument("--json", action="store_true")
    pin_show_pending.set_defaults(func=_cmd_pin_show_pending)

    pin_clear_pending = pin_subparsers.add_parser(
        "clear-pending", help="대기 중인 회전 요청을 적용하지 않고 폐기합니다."
    )
    pin_clear_pending.add_argument("--request-id", help="폐기할 요청 id입니다.")
    pin_clear_pending.add_argument(
        "--force",
        action="store_true",
        help="읽을 수 없는 요청 파일을 파싱하지 않고 지웁니다(id 불필요).",
    )
    pin_clear_pending.add_argument("--confirm", action="store_true")
    pin_clear_pending.set_defaults(func=_cmd_pin_clear_pending)

    register_db_restore(subparsers)

    db_backup = subparsers.add_parser(
        "db-backup",
        help="전용 PostgreSQL 인스턴스(geo/concierge/map/pinvi) 백업을 생성/조회/정리합니다.",
    )
    db_backup_subparsers = db_backup.add_subparsers(dest="db_backup_action", required=True)

    db_backup_create = db_backup_subparsers.add_parser(
        "create", help="지정 role의 pg_dump 백업을 생성합니다."
    )
    db_backup_create.add_argument("role", choices=BACKUP_ROLES)
    db_backup_create.add_argument(
        "--timeout",
        type=int,
        default=14_400,
        help="pg_dump/copy-out 제한 시간(초). geo처럼 큰 인스턴스는 늘려야 합니다.",
    )
    db_backup_create.add_argument(
        "--expected-dump-bytes",
        type=_positive_int,
        default=None,
        help=(
            "디스크 여유 확인에 쓸 dump 크기(바이트)를 직접 준다. 필요량은 여전히 "
            "2배 + 예약분(max(2 GiB, 그 instance의 살아있는 max_wal_size + 1 GiB))이다. "
            "이 자리에서 뜬 dump가 없어 추정이 보수적일 때(비상 백업) 쓴다."
        ),
    )
    db_backup_create.add_argument("--json", action="store_true")
    db_backup_create.set_defaults(func=_cmd_db_backup_create)

    db_backup_list = db_backup_subparsers.add_parser(
        "list", help="지정 role의 백업 이력을 출력합니다."
    )
    db_backup_list.add_argument("role", choices=BACKUP_ROLES)
    db_backup_list.add_argument("--json", action="store_true")
    db_backup_list.set_defaults(func=_cmd_db_backup_list)

    db_backup_gc = db_backup_subparsers.add_parser(
        "gc", help="오래된 백업을 지우고 최신 --keep개만 보존합니다."
    )
    db_backup_gc.add_argument("role", choices=BACKUP_ROLES)
    db_backup_gc.add_argument(
        "--keep", type=int, required=True, help="보존할 최신 백업 개수(1 이상)."
    )
    db_backup_gc.add_argument("--json", action="store_true")
    db_backup_gc.set_defaults(func=_cmd_db_backup_gc)

    db_backup_restore_plan = db_backup_subparsers.add_parser(
        "restore-plan",
        help=(
            "[옛 3종 세트] 이 백업으로 복원하면 무슨 일이 일어나는지 계산합니다(읽기 전용). "
            "엔진 백업의 계획·복원 교체는 'db-restore plan'·'db-restore swap'입니다."
        ),
    )
    db_backup_restore_plan.add_argument("role", choices=BACKUP_ROLES)
    db_backup_restore_plan.add_argument(
        "--file", help="검사할 백업 파일명. 생략하면 가장 최근 백업입니다."
    )
    db_backup_restore_plan.add_argument("--json", action="store_true")
    db_backup_restore_plan.set_defaults(func=_cmd_db_backup_restore_plan)

    db_backup_rehearse_restore = db_backup_subparsers.add_parser(
        "rehearse-restore",
        help=(
            "[옛 3종 세트] 백업을 같은 인스턴스의 scratch DB에 실제로 복원해 검증합니다. "
            "엔진 백업은 'db-restore drill'이고, 옛 백업은 'db-restore adopt-legacy'로 "
            "등록하면 엔진 경로(복원 교체 포함)를 씁니다."
        ),
    )
    db_backup_rehearse_restore.add_argument("role", choices=BACKUP_ROLES)
    db_backup_rehearse_restore.add_argument(
        "--file", help="검사할 백업 파일명. 생략하면 가장 최근 백업입니다."
    )
    db_backup_rehearse_restore.add_argument(
        "--timeout",
        type=int,
        default=14_400,
        help="pg_restore 대기 한도(초). 큰 인스턴스는 넉넉히 늘리세요(기본 4시간).",
    )
    db_backup_rehearse_restore.add_argument("--json", action="store_true")
    db_backup_rehearse_restore.set_defaults(func=_cmd_db_backup_rehearse_restore)

    offbox_sync = subparsers.add_parser(
        "offbox-sync",
        help=(
            "백업과 pin registry 보존본을 설정된 원격 호스트로 옮기고 sha256sum -c로 "
            "재검증합니다(KTDM_OFFBOX_HOST 등 env 필요)."
        ),
    )
    offbox_sync_subparsers = offbox_sync.add_subparsers(
        dest="offbox_sync_action", required=True
    )

    offbox_sync_run = offbox_sync_subparsers.add_parser(
        "run", help="지금 모든 role과 pin registry 보존본을 동기화합니다."
    )
    offbox_sync_run.add_argument(
        "--skip-pin-registry",
        action="store_true",
        help="pin registry 보존본 동기화를 건너뜁니다(백업만).",
    )
    offbox_sync_run.add_argument(
        "--timeout",
        type=int,
        default=14_400,
        help="role별 rsync 대기 한도(초, 기본 4시간).",
    )
    offbox_sync_run.add_argument("--json", action="store_true")
    offbox_sync_run.set_defaults(func=_cmd_offbox_sync_run)

    offbox_sync_status = offbox_sync_subparsers.add_parser(
        "status", help="마지막 동기화 결과를 읽기 전용으로 출력합니다."
    )
    offbox_sync_status.add_argument("--json", action="store_true")
    offbox_sync_status.set_defaults(func=_cmd_offbox_sync_status)

    return parser


def main(argv: list[str] | None = None) -> int:
    parsed_argv = list(sys.argv[1:] if argv is None else argv)
    try:
        # 신규 instance 명령의 설정 오류는 자신의 고정 exit2 경계에서 처리한다.
        # admin-access off는 등록 파일이 없거나 깨졌을 때도 제한을 풀어야 한다.
        if (parsed_argv and parsed_argv[0] not in {"dagster-instance-config", "admin-access"}
                and parsed_argv[0] in _direct_ensure_aliases()):
            parsed_argv = ["ensure", parsed_argv[0], *parsed_argv[1:]]
        parser = build_parser()
        args = parser.parse_args(parsed_argv)
        return int(args.func(args))
    except TARGETS_CONFIG_ERRORS as exc:
        # GM-followups: 깨진 config/docker-targets.yml이 raw traceback 대신
        # registry.py의 이미 명확한 검증 메시지 그대로 stderr에 한 줄로 나가게 한다.
        #
        # 적대적 리뷰 2건(item2-targets-validate 재검토) 반영: 예전에는 여기서
        # bare `ValueError`를 잡았다 — `args.func(args)`가 다시 ~30개 명령
        # 핸들러 전체로 펼쳐지는 자리라, config 오타와 무관한 내부 불변식
        # 위반(예: `compose_service.py`/`c6c_deployment.py`의 "stage is
        # invalid"/"attempt count must be positive" 같은 프로그래밍 버그성
        # assert)까지 같이 삼켜 "config 문제인 척하는 exit 1"로 둔갑시킬 수
        # 있는 표면적이 컸다(오늘은 그 두 사이트가 `_cmd_pinvi_pair` 자신의
        # 더 좁은 `except ValueError`에 먼저 걸려 실제로 새지는 않았지만, 새
        # 명령이 추가될 때마다 그 전제가 계속 성립한다고 보장할 근거가
        # 없었다). `TargetsConfigError`는 registry.py의 스키마/참조 무결성
        # 검증 실패만 표시하는 전용 서브클래스라, 여기서 좁혀 잡아도 이
        # 기능이 원래 고치려던 경로(등록되지 않은 config 오타)는 전혀
        # 좁아지지 않는다 — `resolve_target_name`/
        # `container_id_to_compose_service`의 "잘못된 사용자 입력" 계열
        # bare `ValueError`는 여전히 각 `_cmd_*`의 기존 로컬 `except
        # ValueError`가 그대로 처리한다(이 부분은 이 커밋 이전부터 있던
        # 동작이라 손대지 않았다).
        print(_targets_config_error_text(exc), file=sys.stderr)
        sys.exit(1)
    except Exception as exc:  # noqa: BLE001 - last output boundary: never an unscrubbed traceback
        # 명령 처리기가 잡지 않은 예외는 Python 기본 traceback으로 나가 비밀을 싣고 갔다. 같은 원문을
        # 가린 채 내고 같은 종료 코드(1)로 끝낸다.
        _emit_failure_detail(exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
