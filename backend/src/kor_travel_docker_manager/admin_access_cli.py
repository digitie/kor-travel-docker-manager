"""`ktdctl admin-access …` — 관리 화면 포트의 접속 제한(docs/admin-access.md)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from kor_travel_docker_manager.services import admin_access, registry
from kor_travel_docker_manager.services.errors import DeploymentContractError
from kor_travel_docker_manager.services.registry import TargetsConfigError


def _proxies() -> tuple[str, ...]:
    return admin_access.proxies_from_env(registry.root_env_value(admin_access.PROXY_ENV))


def _status(manager: admin_access.AdminAccess, *, as_json: bool) -> int:
    config = registry.load_targets_config()
    try:
        proxies, note = _proxies(), None
    except admin_access.AdminAccessError as exc:
        proxies, note = None, str(exc)
    result = manager.status(host=registry.current_host(config), config=config, proxies=proxies)
    if note and any(item["limited"] for item in result["targets"]):
        result["problems"].append(note)
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"{result['host']}: {result['state']}")
        if result["seconds_left"] is not None:
            print(f"  {result['seconds_left']}초 뒤 풀립니다. 확인이 끝나면 ktdctl admin-access confirm")
        for item in result["targets"]:
            label = "제한 안 함" if not item["limited"] else "제한" if item["confirmed"] else "제한(확인 대기)"
            print(f"  {item['target']:12s} {item['port']}  {label}")
        if result["blocked_packets"] is not None:
            print(f"  막은 패킷 {result['blocked_packets']}")
        for problem in result["problems"]:
            print(f"  확인 필요: {problem}")
    return 1 if result["problems"] else 0


def _cmd(args: argparse.Namespace) -> int:
    manager = admin_access.AdminAccess()
    action = args.admin_access_action
    try:
        if os.geteuid() != 0:
            raise admin_access.AdminAccessError("root로 실행해야 합니다")
        if action == "status":
            return _status(manager, as_json=args.json)
        if action == "confirm":
            kept = manager.confirm()
            print(f"확정했습니다. 재부팅 뒤에도 유지됩니다: {', '.join(guard.target for guard in kept.guards)}")
            return 0
        if action == "off":
            left = manager.off(registry.resolve_target_name(args.target) if args.target else None)
            print("모두 풀었습니다" if left is None else f"풀었습니다. 남은 제한: {', '.join(g.target for g in left.guards)}")
            return 0
        config = registry.load_targets_config()
        target = registry.resolve_target_name(args.target)
        where = {"host": registry.current_host(config), "config": config, "proxies": _proxies()}
        if action == "plan":
            print(admin_access.render(manager.proposed(target, **where)), end="")
            return 0
        rules = manager.apply(target, **where)
        print(
            f"넣었습니다: {', '.join(guard.target for guard in rules.guards)}. "
            f"{admin_access.HOLD_SECONDS}초 안에 확인하고 `ktdctl admin-access confirm`을 하지 않으면 원래대로 돌아갑니다"
        )
        return 0
    except (DeploymentContractError, TargetsConfigError, OSError) as exc:
        print(f"admin-access {action}: {exc}", file=sys.stderr)
        return 2


def add_admin_access_parser(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "admin-access", help="관리 화면 포트에 접속할 수 있는 곳을 제한합니다(docs/admin-access.md)."
    )
    actions = parser.add_subparsers(dest="admin_access_action", required=True)
    for action, text in (
        ("plan", "apply가 넣을 규칙을 출력만 합니다."),
        ("apply", f"앱 하나를 제한에 더합니다. {admin_access.HOLD_SECONDS}초 안에 confirm하지 않으면 되돌아갑니다."),
    ):
        child = actions.add_parser(action, help=text)
        child.add_argument("target")
        child.set_defaults(func=_cmd)
    actions.add_parser("confirm", help="넣은 규칙을 확정합니다. 재부팅 뒤에도 유지됩니다.").set_defaults(func=_cmd)
    off = actions.add_parser("off", help="앱 하나(이름이 없으면 전부)의 제한을 바로 풉니다.")
    off.add_argument("target", nargs="?")
    off.set_defaults(func=_cmd)
    status = actions.add_parser("status", help="걸린 제한과 저장된 규칙이 같은지 봅니다. 종료 코드 0 정상, 1 확인 필요, 2 확인 불가.")
    status.add_argument("--json", action="store_true")
    status.set_defaults(func=_cmd)
