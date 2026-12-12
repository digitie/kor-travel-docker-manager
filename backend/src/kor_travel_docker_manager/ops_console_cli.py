"""`ktdctl ops-monitor …`·`ktdctl ops-console env` — 공용 운영 콘솔의 Manager 몫 명령(ADR-73).

- `ops-monitor provision [--target T] [--dry-run] [--print-sql]`: 이 호스트의 공용 PostgreSQL에서 모니터 역할을 맞추고, 이
  호스트에 도는 운영 콘솔 앱(registry `ops_console`)의 DB마다 `ops_monitor`를 멱등하게 만든다. 앱 DB를 만들지는 않는다.
- `ops-monitor verify [--target T] [--json]`: 불변 조건과 runtime 역할 smoke를 본다. 종료 코드 0 = 위반 없음
  (`unavailable` 포함), 1 = 위반·오류·DB 없음.
- `ops-console env <target> [--format dotenv|json]`: 앱 API가 받을 KT_OPS_* 값을 렌더한다 — Manager compose 밖에서 도는
  앱(형제 저장소 compose의 transport, Manager 설치 전 odroid 호스트 compose의 geo·weather)의 배포 env에 붙일 줄이다.
  비밀(bot token·ticket 서명 비밀)은 값을 내지 않고 root `.env` 키와 설정 여부(`set`/`EMPTY`)만 보인다.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from kor_travel_docker_manager.services import ops_console, ops_monitor, registry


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
              f"{ops_console.ticket_secret_source(item)}. Manager compose 밖(odroid 호스트 compose·형제 저장소)이면 "
              "그 둘의 env에 손으로 넣는다")
        print("\n".join(lines))
    return 0


def add_ops_console_parsers(subparsers: Any) -> None:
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
