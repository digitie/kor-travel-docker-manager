"""`ktdctl ops-monitor …`·`ops-console env`·`ui-password …` — 공용 운영 콘솔의 Manager 몫 명령(ADR-73).

- `ops-monitor provision [--target T] [--dry-run] [--print-sql]`: 이 호스트의 공용 PostgreSQL에서 모니터 역할을 맞추고, 이
  호스트에 도는 운영 콘솔 앱(registry `ops_console`)의 DB마다 `ops_monitor`를 멱등하게 만든다. 앱 DB를 만들지는 않는다.
- `ops-monitor verify [--target T] [--json]`: 불변 조건과 runtime 역할 smoke를 본다. 종료 코드 0 = 위반 없음
  (`unavailable` 포함), 1 = 위반·오류·DB 없음.
- `ops-console env <target> [--format dotenv|json]`: 앱 API가 받을 KT_OPS_* 값을 렌더한다 — Manager compose 밖에서 도는
  앱(형제 저장소 compose의 transport, Manager 설치 전 odroid 호스트 compose의 geo·weather)의 배포 env에 붙일 줄이다.
  비밀(bot token·ticket 서명 비밀)은 값을 내지 않고 root `.env` 키와 설정 여부(`set`/`EMPTY`)만 보인다.
- `ui-password status [--json]`: 앱 관리 화면의 비밀번호 변경 기능이 켜져 있는지와 조치를 앱마다 보인다. 바꾸지 않는다.
- `ui-password prepare|enable|disable|retire-initial|restore|reset <앱>`·`backup`·`gate`: 저장소를 준비하고 켜고 끄고 뜨고, 배포 전에 본다(docs/ui-password.md).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from kor_travel_docker_manager.services import (
    ops_console,
    ops_monitor,
    registry,
    ui_password_rotation,
    ui_password_store,
)
from kor_travel_docker_manager.services.c6c_deployment import manager_mutation_lock
from kor_travel_docker_manager.services.errors import DeploymentContractError
from kor_travel_docker_manager.services.registry import TargetsConfigError
from kor_travel_docker_manager.services.service_release import ServiceReleaseError


def _selected_apps(args: argparse.Namespace, config: dict[str, Any]) -> list[ops_console.OpsConsoleApp]:
    host = registry.current_host(config)
    apps = ops_console.apps_on_host(host, config)
    if args.target:
        target = registry.resolve_target_name(args.target)
        chosen = [item for item in ops_console.apps(config) if item.target == target]
        if not chosen:
            raise SystemExit(f"target {target} has no ops_console block")
        if chosen[0] not in apps:
            raise SystemExit(f"target {target} does not run on this host ({host})")
        apps = chosen
    return apps


def _print_results(results: list[ops_monitor.DatabaseResult], *, as_json: bool, host: str) -> None:
    if as_json:
        print(json.dumps({"host": host, "databases": [r.to_json() for r in results]}, ensure_ascii=False, indent=2))
        return
    for result in results:
        print(f"{result.app:10s} {result.database:24s} {result.state}" + (f"  {result.message}" if result.message else ""))
        for check in result.checks:
            if check["state"] != "ok":
                print(f"    {check['check']}: {check['state']} — {check['detail']}")


def _cmd_provision(args: argparse.Namespace) -> int:
    config = registry.load_targets_config()
    host = registry.current_host(config)
    apps = _selected_apps(args, config)
    if not apps:
        print(f"no ops console app runs on {host}")
        return 0
    if args.print_sql:
        print(f"-- bootstrap DB\n{ops_monitor.role_sql()}")
        for item in apps:
            print(f"-- \\connect {item.database}\n{ops_monitor.provision_sql(item.database, item.runtime_roles)}")
        return 0
    if args.dry_run:
        for item in apps:
            print(f"would provision {ops_monitor.SCHEMA} in {item.database} (EXECUTE → {', '.join(item.runtime_roles)})")
        return 0
    try:
        instance = ops_monitor.local_instance(config)
    except ops_monitor.OpsMonitorError as exc:
        print(f"ops-monitor: {exc}", file=sys.stderr)
        return 2
    ok, results = ops_monitor.provision(apps, instance)
    _print_results(results, as_json=args.json, host=host)
    return 0 if ok else 1


def _cmd_verify(args: argparse.Namespace) -> int:
    config = registry.load_targets_config()
    host = registry.current_host(config)
    apps = _selected_apps(args, config)
    if not apps:
        print(f"no ops console app runs on {host}")
        return 0
    try:
        instance = ops_monitor.local_instance(config)
    except ops_monitor.OpsMonitorError as exc:
        print(f"ops-monitor: {exc}", file=sys.stderr)
        return 2
    ok, results = ops_monitor.verify(apps, instance)
    _print_results(results, as_json=args.json, host=host)
    return 0 if ok else 1


def _cmd_env(args: argparse.Namespace) -> int:
    config = registry.load_targets_config()
    target = registry.resolve_target_name(args.target)
    chosen = [item for item in ops_console.apps(config) if item.target == target]
    if not chosen:
        print(f"target {target} has no ops_console block", file=sys.stderr)
        return 2
    item = chosen[0]
    sources = {name: registry.root_env_value(name) for name in ops_console.source_variables(item, config)}
    lines = ops_console.render_dotenv(item, config, sources)
    if args.format == "json":
        values = {}
        for line in lines:
            if line.startswith("#"):
                key = line[2:].split("=", 1)[0]
                values[key] = {"secret": True, "set": "EMPTY" not in line}
            else:
                key, value = line.split("=", 1)
                values[key] = value
        print(json.dumps({"target": target, "api_service": item.api_service,
                          "ticket_issuers": list(item.ticket_issuers), "ticket_verifiers": list(item.ticket_verifiers),
                          "env": values}, ensure_ascii=False, indent=2))
    else:
        where = (f"compose 서비스 `{item.api_service}`(Manager compose가 이미 싣는다)" if item.api_service
                 else "형제 저장소 배포 env")
        print(f"# {item.app} 운영 콘솔 env — 대상: {where}")
        services = item.ticket_services
        print(f"# {ops_console.ENV_TICKET_SECRET}: 서비스 {len(services)}개 모두 같은 값이 필요하다 — 발급자"
              f"({', '.join(item.ticket_issuers)})·검증자({', '.join(item.ticket_verifiers)}). 원천 root .env "
              f"{ops_console.ticket_secret_source(item)}. Manager compose 밖(호스트 compose·형제 저장소)이면 "
              "그 둘의 env에 손으로 넣는다")
        print("\n".join(lines))
    return 0


def _cmd_ui_password_status(args: argparse.Namespace) -> int:
    rows = ui_password_rotation.read_statuses()
    if args.json:
        print(json.dumps({"apps": ui_password_rotation.payload(rows)}, ensure_ascii=False, indent=2))
    else:
        print("\n".join(row.text for row in rows))
    return {"ok": 0, "warn": 1, "unknown": 2}[ui_password_rotation.overall(rows)]


def _cmd_ui_password_change(args: argparse.Namespace) -> int:
    """`reset`만 비밀번호를 새로 정한다. 나머지는 저장소를 준비하고 켜고 끄고 뜬다. 실패 문구에도 값을 싣지 않는다."""

    action = args.ui_password_action
    try:
        if action == "backup":
            report = ui_password_store.backup(keep=args.keep)
        elif not args.confirm:
            shares = ui_password_rotation.BY_APP[args.app].shares if action in {"reset", "restore"} else ""
            print("변경하려면 --confirm이 필요합니다"
                  + (f". 관리 화면을 멈추고 하는 일이라 그동안 {shares}도 열리지 않습니다" if shares else ""), file=sys.stderr)
            return 2
        else:
            with manager_mutation_lock():
                if action == "prepare":
                    report = ui_password_store.prepare(args.app, image=args.image, module_image=args.module_image)
                elif action == "enable":
                    report = ui_password_store.enable(args.app, image=args.image)
                elif action == "disable":
                    report = ui_password_store.disable(args.app)
                elif action == "restore":
                    report = ui_password_store.restore(args.app, args.source, image=args.image)
                elif action == "reset":
                    report = ui_password_store.reset(args.app, image=args.image, module_image=args.module_image)
                elif action == "forget-previous":
                    report = ui_password_store.forget_previous(args.app)
                else:
                    report = ui_password_store.retire_initial(args.app)
    except (ui_password_store.UiPasswordError, DeploymentContractError, ServiceReleaseError, TargetsConfigError) as exc:
        print(f"멈췄다: {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError) as exc:
        print(f"멈췄다: {type(exc).__name__}", file=sys.stderr)
        return 2
    print("\n".join(report))
    return 0


def _cmd_ui_password_gate(args: argparse.Namespace) -> int:
    """Manager 밖에서 compose를 돌리는 배포(Transport·Forest 저장소, 호스트 compose)의 관문. 문서에 비밀이 있어 출력하지 않는다."""

    app = ui_password_rotation.BY_APP[args.app]
    try:
        document = json.load(sys.stdin)
        service = document["services"][app.service]
        if args.image:
            service["image"] = args.image
        found = ui_password_store.problems(document, [app.service], project=document.get("name"))
    except (ValueError, KeyError, TypeError):
        print(f"멈췄다: `docker compose … config --format json`에 {app.service}가 없다", file=sys.stderr)
        return 2
    if found:
        print("멈췄다: " + "; ".join(found), file=sys.stderr)
        return 1
    print(f"{app.title}: 배포해도 된다")
    return 0


def add_ops_console_parsers(subparsers: Any) -> None:
    password = subparsers.add_parser(
        "ui-password", help="앱 관리 화면의 비밀번호 변경 기능을 보고 준비하고 켭니다(docs/ui-password.md)."
    )
    password_actions = password.add_subparsers(dest="ui_password_action", required=True)
    for action, text in (
        ("prepare", "해시·볼륨·저장소를 준비하고 확인합니다. 있는 저장소는 바꾸지 않습니다."),
        ("enable", "배포 env 파일에 저장소 경로를 넣습니다. 다음 재생성부터 켜집니다."),
        ("disable", "한 번도 바꾸지 않았고(버전 0) 더한 계정이 없는 앱만 끕니다."),
        ("retire-initial", "첫 변경 뒤 env의 처음 해시를 폐기합니다."),
        ("forget-previous", "켤 때 돌던 이전 이미지로 되돌리는 것을 막습니다(PinVi)."),
        ("restore", "멈춘 앱의 저장소를 백업으로 되돌리고 모든 로그인을 끝냅니다. 그때의 비밀번호가 다시 통합니다."),
        ("reset", "멈춘 앱의 첫 계정을 새 비밀번호로 되살립니다. 쓸 수 있는 저장소가 없을 때만 새로 만듭니다."),
    ):
        child = password_actions.add_parser(action, help=text)
        child.add_argument("app", choices=sorted(ui_password_rotation.BY_APP))
        child.add_argument("--confirm", action="store_true")
        if action == "restore":
            child.add_argument("--from", dest="source", type=Path, required=True, help="backup이 만든 .sqlite 파일.")
        if action in {"prepare", "enable", "restore", "reset"}:
            child.add_argument("--image", help="배포할 이미지 ID. 기본은 실행 중인 컨테이너의 이미지입니다.")
        if action in {"prepare", "reset"}:
            child.add_argument("--module-image", help="앱 이미지에 공용 모듈이 없을 때(Map) 저장소를 만들 이미지입니다.")
        child.set_defaults(func=_cmd_ui_password_change)
    password_gate = password_actions.add_parser(
        "gate", help="표준 입력의 compose 문서(config --format json)로 배포해도 되는지 봅니다. 아니면 1로 끝납니다."
    )
    password_gate.add_argument("app", choices=sorted(ui_password_rotation.BY_APP))
    password_gate.add_argument("--image", help="새로 띄울 이미지 ID(문서에 image가 없을 때).")
    password_gate.set_defaults(func=_cmd_ui_password_gate)
    password_backup = password_actions.add_parser("backup", help="켠 앱의 저장소를 KTDM_BACKUP_ROOT/ui_password에 뜹니다.")
    password_backup.add_argument("--keep", type=int, default=7)
    password_backup.set_defaults(func=_cmd_ui_password_change)
    password_status = password_actions.add_parser(
        "status", help="이 호스트의 앱별 가용 여부·로그인 방식·조치. 종료 코드 0 정상·꺼짐, 1 설정 확인 필요, 2 확인 불가."
    )
    password_status.add_argument("--json", action="store_true")
    password_status.set_defaults(func=_cmd_ui_password_status)

    monitor = subparsers.add_parser(
        "ops-monitor", help="앱 DB마다 ops_monitor(자기 DB 활동만 보는 SECURITY DEFINER 함수)를 만들거나 검증합니다."
    )
    actions = monitor.add_subparsers(dest="ops_monitor_action", required=True)
    provision = actions.add_parser("provision", help="이 호스트의 운영 콘솔 앱 DB에 ops_monitor를 멱등하게 만듭니다.")
    provision.add_argument("--target", help="한 target만(registry ops_console이 있는 것).")
    provision.add_argument("--dry-run", action="store_true", help="무엇을 할지만 출력합니다.")
    provision.add_argument("--print-sql", action="store_true", help="실행할 SQL을 출력만 합니다(비밀 없음).")
    provision.add_argument("--json", action="store_true")
    provision.set_defaults(func=_cmd_provision)
    verify = actions.add_parser("verify", help="ops_monitor 불변 조건과 runtime 역할 호출을 검증합니다.")
    verify.add_argument("--target", help="한 target만.")
    verify.add_argument("--json", action="store_true")
    verify.set_defaults(func=_cmd_verify)

    console = subparsers.add_parser("ops-console", help="공용 운영 콘솔 앱 env를 렌더합니다(비밀 값은 내지 않음).")
    console_actions = console.add_subparsers(dest="ops_console_action", required=True)
    env = console_actions.add_parser("env", help="앱 API가 받을 KT_OPS_* env를 렌더합니다.")
    env.add_argument("target")
    env.add_argument("--format", choices=["dotenv", "json"], default="dotenv")
    env.set_defaults(func=_cmd_env)
