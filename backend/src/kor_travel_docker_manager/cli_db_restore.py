"""`ktdctl db-restore` — Common 백업 엔진(manifest v2) 위의 복원 명령.

옛 `db-backup restore-plan`·`rehearse-restore`(3종 세트 판정·scratch 리허설)를 대신한다. 공용 instance의
파괴적 복원(교체·되돌림·latch 해소·이전 DB 삭제)은 root로만 돈다(설계 §2: 실행자는 Manager뿐, 컨테이너
정지·`docker exec --user root`가 필요). 계획·drill·목록·상태는 같은 경로를 읽기만 한다.

종료 코드: 0 성공, 1 판정 실패(계획 차단·실행 실패·검증 실패), 2 도구·입력 오류.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from typing import Any

from kor_travel_docker_manager.services import backup_engine
from kor_travel_docker_manager.services.standalone_backup import (
    BACKUP_ROLES,
    StandaloneBackupError,
)
from kor_travel_docker_manager.services.compose_service import get_env_path
from kor_travel_docker_manager.services.secret_scrub import scrub_failure_text

_DESTRUCTIVE = ("swap", "rollback", "resolve", "drop-previous", "create", "gc", "adopt-legacy")


def _out(args: argparse.Namespace, payload: Any, text: str) -> None:
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(text)


def _fail(args: argparse.Namespace, exc: BaseException) -> int:
    message = scrub_failure_text(str(exc), get_env_path())
    if args.json:
        code = getattr(exc, "code", "ERROR")
        print(json.dumps({"status": "failed", "code": code, "detail": message},
                         ensure_ascii=False))
    print(message, file=sys.stderr)
    return 2


def _executor() -> str:
    """실행 주체: sudo를 거쳤으면 원래 사용자, 아니면 실행 uid 이름. 호출자가 준 문자열은 믿지 않는다."""
    return os.environ.get("SUDO_USER") or getpass.getuser()


def _require_root(args: argparse.Namespace) -> int | None:
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        print(f"db-restore {args.db_restore_action} requires root", file=sys.stderr)
        return 2
    return None


def _findings_text(findings: list[dict[str, Any]]) -> str:
    return "\n".join(
        f"  [{'차단' if f['blocking'] else '참고'}] {f['code']}"
        + (f" — {f['message']}" if f.get("message") else "") for f in findings)


def _cmd(args: argparse.Namespace) -> int:
    action = args.db_restore_action
    if action in _DESTRUCTIVE:
        denied = _require_root(args)
        if denied is not None:
            return denied
    try:
        if action == "list":
            rows = backup_engine.list_engine_backups(args.role)
            _out(args, {"backups": rows}, "\n".join(
                f"{r['backup_id']}  {r['role']:<16} {r['state']:<10} "
                f"{r.get('dump_format') or '-':<9} v{r.get('schema_version') or '?'}  "
                f"{r.get('size_bytes') or 0} bytes" for r in rows) or "엔진 백업이 없습니다.")
            return 0
        if action == "legacy":
            items = backup_engine.legacy_candidates(args.role)
            _out(args, {"items": items}, "\n".join(i["backup_filename"] for i in items)
                 or "등록할 옛 백업이 없습니다.")
            return 0
        ctx = backup_engine.EngineContext.for_role(args.role, jobs=getattr(args, "jobs", 4))
        if action == "plan":
            plan = backup_engine.plan_json(ctx, args.backup_id)
            _out(args, plan, "\n".join([
                f"대상      {plan['database']} ← {plan['backup_id']}",
                f"staging   {plan['staging']}",
                f"이전 DB   {plan['previous']}",
                f"확인 문구 {plan['confirm_phrase']}",
                f"token     {plan['plan_digest']}",
                f"run_id    {plan['run_id']}",
                _findings_text(plan["findings"]),
                "실행 가능합니다." if plan["can_run"] else "이 계획으로는 실행할 수 없습니다.",
            ]))
            return 0 if plan["can_run"] else 1
        if action == "swap":
            record = backup_engine.execute_restore(
                ctx, args.backup_id, run_id=args.run_id, plan_digest=args.plan_digest,
                confirm=args.confirm, reason=args.reason, executor=_executor(),
                on_phase=None if args.json else lambda event: print(
                    f"  {event.get('name')}: {event.get('status')}", file=sys.stderr))
            _out(args, record, backup_engine.phase_summary(record))
            return 0 if record["state"] == "done" else 1
        if action == "status":
            status = backup_engine.serving_status(ctx)
            _out(args, status, json.dumps(status, ensure_ascii=False))
            return 0 if status["ok"] else 1
        if action == "runs":
            items = backup_engine.runs(args.role)
            _out(args, {"runs": items}, "\n".join(
                f"{r['run_id']}  {r.get('kind')}  {backup_engine.phase_summary(r)}" for r in items)
                or "실행 기록이 없습니다.")
            return 0
        if action == "drill":
            result = backup_engine.drill(ctx, args.backup_id)
            _out(args, result, ("검증됐습니다." if result["ok"] else "검증되지 않았습니다.")
                 + "\n" + _findings_text(result["findings"]))
            return 0 if result["ok"] else 1
        if action == "verify":
            result = backup_engine.verify(ctx, args.backup_id, level=args.level)
            _out(args, result, ("통과" if result["ok"] else "실패") + "\n"
                 + _findings_text(result["findings"]))
            return 0 if result["ok"] else 1
        if action == "rollback":
            record = backup_engine.rollback(ctx, args.run_id, confirm=args.confirm,
                                            reason=args.reason, executor=_executor())
            _out(args, record, backup_engine.phase_summary(record))
            return 0 if record["state"] == "done" else 1
        if action == "resolve":
            record = backup_engine.resolve(ctx, args.run_id, confirm=args.confirm,
                                           executor=_executor())
            _out(args, record, backup_engine.phase_summary(record))
            return 0
        if action == "drop-previous":
            dropped = backup_engine.drop_previous_db(ctx, args.run_id, confirm=args.confirm,
                                                     executor=_executor())
            _out(args, {"dropped": dropped}, "지웠습니다." if dropped else "지우지 않았습니다"
                 "(연결을 받는 중이거나 OID가 기록과 다릅니다).")
            return 0 if dropped else 1
        if action == "create":
            options = backup_engine.CreateOptions(args.format, args.manifest_version, args.jobs)
            manifest = backup_engine.create(ctx, options=options)
            _out(args, manifest.to_json(), f"{manifest.backup_id} ({manifest.dump_format}, "
                 f"manifest v{manifest.schema_version}, {manifest.dump['size_bytes']} bytes)")
            return 0
        if action == "gc":
            info = backup_engine.read_database_info(ctx.tools, ctx.target.database)
            result = backup_engine.gc(args.role, keep=args.keep, dry_run=not args.apply,
                                      system_identifier=info.system_identifier if info else None)
            _out(args, result, json.dumps(result, ensure_ascii=False))
            return 0
        if action == "adopt-legacy":
            manifest = backup_engine.adopt_legacy(ctx, args.file)
            _out(args, manifest.to_json(), f"{args.file} → {manifest.backup_id}")
            return 0
    except (backup_engine.BackupEngineError, StandaloneBackupError) as exc:
        return _fail(args, exc)
    raise AssertionError(action)


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "db-restore",
        help="Common 백업 엔진(manifest v2)으로 백업·검증·복원 교체·되돌림을 합니다"
             "(옛 db-backup restore-plan·rehearse-restore 대체).",
    )
    actions = parser.add_subparsers(dest="db_restore_action", required=True)

    def add(name: str, help_text: str, *, role: bool = True, backup_id: bool = False,
            run_id: bool = False) -> argparse.ArgumentParser:
        sub = actions.add_parser(name, help=help_text)
        if role:
            sub.add_argument("role", choices=BACKUP_ROLES)
        if backup_id:
            sub.add_argument("backup_id")
        if run_id:
            sub.add_argument("run_id")
        sub.add_argument("--json", action="store_true")
        sub.set_defaults(func=_cmd)
        return sub

    listing = actions.add_parser("list", help="엔진 백업 목록(v1·v2).")
    listing.add_argument("role", nargs="?", choices=BACKUP_ROLES)
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(func=_cmd)
    add("legacy", "엔진에 아직 등록하지 않은 옛 3종 세트 백업.")
    add("plan", "복원 교체 계획(쓰기 없음). 확인 문구·token·run_id를 낸다.", backup_id=True)
    swap = add("swap", "복원 교체 실행(root). plan이 낸 run_id·token·문구가 필요하다.",
               backup_id=True)
    swap.add_argument("--run-id", required=True)
    swap.add_argument("--plan-digest", required=True)
    swap.add_argument("--confirm", required=True, help="RESTORE <db> FROM <backup_id>")
    swap.add_argument("--reason", required=True, help="5~500자 사유")
    add("status", "서비스 DB 연결 허용과 latch된 실행.")
    add("runs", "실행 기록 목록.")
    add("drill", "scratch DB에 복원해 확인하고 지운다(운영 DB는 그대로).", backup_id=True)
    verify = add("verify", "checksum·manifest·TOC 검증(쓰기 없음).", backup_id=True)
    verify.add_argument("--level", choices=("quick", "toc"), default="toc")
    rollback = add("rollback", "완료된 교체를 되돌린다(root).", run_id=True)
    rollback.add_argument("--confirm", required=True, help="ROLLBACK <db> TO <prev>")
    rollback.add_argument("--reason", required=True)
    resolve = add("resolve", "멈춘 실행을 카탈로그 기준으로 복구한다(root).", run_id=True)
    resolve.add_argument("--confirm", required=True, help="RESOLVE <run_id>")
    drop = add("drop-previous", "보존한 이전 DB를 OID 확인 뒤 지운다(root).", run_id=True)
    drop.add_argument("--confirm", required=True, help="DROP <prev>")
    create = add("create", "엔진 형식으로 백업한다(root).")
    create.add_argument("--format", choices=("directory", "custom"), default="custom")
    create.add_argument("--manifest-version", type=int, choices=(1, 2), default=2)
    create.add_argument("--jobs", type=int, default=1)
    gc = add("gc", "엔진 백업 보존 정리(기본 dry-run, root).")
    gc.add_argument("--keep", type=int, required=True)
    gc.add_argument("--apply", action="store_true", help="실제로 지운다")
    adopt = add("adopt-legacy", "옛 3종 세트 하나를 엔진 v1 artifact로 등록한다(root).")
    adopt.add_argument("--file", required=True, help="<role>-<ts>.dump")
