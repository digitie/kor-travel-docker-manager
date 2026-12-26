"""Common 백업 엔진 복원 API — 공용 `@kor-travel/ui/backup-restore` 복원 대화의 서버 쪽.

UI 계약(Common 설계 `backup-restore.md` §8): 계획 조회 → 실행(`run_id`를 즉시 돌려주는 비동기) →
2초 간격 진행 조회. 서버가 문구·`plan_digest`·권한을 다시 판정한다(UI 확인은 편의다).

권한: 목록·진행 조회는 viewer(라우터 기본), 계획·drill은 operator(옛 `restore-plan`·
`rehearse-restore`와 같은 급 — DB를 바꾸지 않는다), **복원 교체는 admin**(파괴적, AC-10~15).
실행 시작은 감사 기록에 남긴다. 실행 기록의 정본은 엔진의 `<root>/<role>/.runs/<run_id>.json`이고
job 기록은 진행 표시일 뿐이다(프로세스가 죽으면 사라진다).
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from kor_travel_docker_manager.api.roles import require_admin_role, require_operator, require_viewer
from kor_travel_docker_manager.services import backup_engine, backup_public_text
from kor_travel_docker_manager.services._common.request_id import current_request_id
from kor_travel_docker_manager.services._common_backup.db_backup import BackupError
from kor_travel_docker_manager.services.auth_service import (
    AdminSessionContext,
    record_login_audit_event,
)
from kor_travel_docker_manager.services.job_runner import (
    JobConflictError,
    JobNotFoundError,
    job_runner,
)
from kor_travel_docker_manager.services.standalone_backup import (
    BACKUP_ROLES,
    BackupRole,
    StandaloneBackupError,
    role_database,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/backup-engine", tags=["backup-engine"],
                   dependencies=[Depends(require_viewer)])

_RUN_ID = r"^[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}$"
#: 실행 요청을 받은 뒤 엔진 기록이 생기기 전(계획 재계산 = 덤프 전체 해시)의 진행을 잇는다.
_PENDING_KIND = "db_restore_swap"
_DRILL_KIND = "db_restore_drill"
#: 실행 기록을 만든 요청의 번호. 화면이 로그를 찾게 하는 데만 쓰며, 다시 띄우면 사라진다.
_run_requests: dict[tuple[str, str], str | None] = {}
_JOB_ERROR = re.compile(r"^(?:[A-Za-z]+Error: )?([A-Z][A-Z0-9_]{1,63})(?:: (.*))?$", re.DOTALL)


class RestoreExecuteBody(BaseModel):
    """`@kor-travel/ui/backup-restore-model`의 `RestoreExecuteRequest`."""

    backup_id: str = Field(..., pattern=_RUN_ID)
    run_id: str = Field(..., pattern=_RUN_ID)
    plan_digest: str = Field(..., pattern=r"^[0-9a-f]{64}$")
    confirm: str = Field(..., min_length=1, max_length=200)
    reason: str = Field(..., min_length=1, max_length=2000)


def _role(role: str) -> str:
    if role not in BACKUP_ROLES:
        raise HTTPException(status_code=400, detail={"code": "ROLE_UNKNOWN", "message": role})
    return role


def _http(exc: Exception, *, what: str = "backup engine request", unknown_code: str = "BACKUP_ENGINE_FAILED",
          status: int | None = None) -> HTTPException:
    """어떤 예외든 원문은 로그에만 남기고 화면에 보내도 되는 응답으로 바꾼다. 예상 밖의 예외는 500이다."""
    if isinstance(exc, (BackupError, StandaloneBackupError)):
        exc = backup_engine.engine_error(exc)
    known = isinstance(exc, backup_engine.BackupEngineError)
    public = backup_public_text.public_error(exc, what=what, unknown_code=unknown_code)
    if status is None:
        status = 500 if not known else 400 if public.code in ("NAME_INVALID", "ROLE_UNKNOWN") else 409
    return HTTPException(status_code=status, detail={"code": public.code, "message": public.message})


def _context(role: str) -> backup_engine.EngineContext:
    try:
        return backup_engine.EngineContext.for_role(role)
    except Exception as exc:  # noqa: BLE001 - 어떤 실패도 원문은 로그에만 남긴다
        raise _http(exc) from exc


async def _audit(request: Request, session: AdminSessionContext, *, reason: str,
                 detail: dict[str, Any]) -> str | None:
    try:
        await asyncio.to_thread(
            record_login_audit_event, request, event_type="backup", outcome="succeeded",
            attempted_username=session.username, reason=reason,
            session_id_hash=session.session_id_hash, detail=detail)
    except Exception:
        logger.critical("%s audit event failed to record (%s)", reason, detail, exc_info=True)
        return "started, but the audit log entry failed to record"
    return None


@router.get("/backups")
def get_engine_backups(role: str | None = Query(default=None)) -> dict[str, Any]:
    """엔진 artifact 목록(v2). 옛 3종 세트 목록은 `GET /backups`."""
    if role is not None:
        _role(role)
    try:
        backups = backup_engine.list_engine_backups(role)
    except Exception as exc:  # noqa: BLE001 - 어떤 실패도 원문은 로그에만 남긴다
        raise _http(exc, what="backup list", status=503) from exc
    return {"backups": backups, "roles": list(BACKUP_ROLES)}


@router.get("/{role}/legacy-candidates")
def get_legacy_candidates(role: str) -> dict[str, Any]:
    """엔진에 아직 등록하지 않은 옛 백업. 등록은 CLI `ktdctl db-restore adopt-legacy`(root)."""
    _role(role)
    try:
        return {"items": backup_engine.legacy_candidates(role)}
    except Exception as exc:  # noqa: BLE001 - 어떤 실패도 원문은 로그에만 남긴다
        raise _http(exc, what=f"legacy candidates {role}", status=503) from exc


@router.get("/{role}/backups/{backup_id}/plan")
async def get_restore_plan(
    role: str,
    backup_id: str,
    _session: Annotated[AdminSessionContext, Depends(require_operator)],
    run_id: str | None = Query(default=None, pattern=_RUN_ID),
) -> dict[str, Any]:
    """쓰기 없는 계획. 덤프 전체를 해시하므로 thread에서 돈다."""
    _role(role)

    def compute() -> dict[str, Any]:
        return backup_public_text.public_findings(
            backup_engine.plan_json(_context(role), backup_id, run_id=run_id), what=f"restore plan {role}")

    try:
        return await asyncio.to_thread(compute)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - 어떤 실패도 원문은 로그에만 남긴다
        raise _http(exc, what=f"restore plan {role}", unknown_code="PLAN_FAILED") from exc


@router.post("/{role}/restore", status_code=202)
async def post_restore(
    role: str,
    body: RestoreExecuteBody,
    request: Request,
    session: Annotated[AdminSessionContext, Depends(require_admin_role)],
) -> dict[str, Any]:
    """복원 교체 시작. 응답은 즉시 `run_id`이고 진행은 `GET /{role}/runs/{run_id}`."""
    _role(role)
    ctx = await asyncio.to_thread(_context, role)
    if ctx.writers is None:
        raise HTTPException(status_code=409, detail={
            "code": "PLAN_BLOCKED", "message": "WRITERS_UNCONFIGURED"})
    executor = session.username or "admin"

    def own(_phase: dict[str, Any]) -> None:
        # 엔진은 실행 기록을 만든 실행에서만 단계를 알린다. 같은 run_id로 다시 보낸 요청은 여기 오지 않는다.
        _run_requests[(role, body.run_id)] = current_request_id()

    def run() -> dict[str, Any]:
        record = backup_engine.execute_restore(
            ctx, body.backup_id, run_id=body.run_id, plan_digest=body.plan_digest,
            confirm=body.confirm, reason=body.reason, executor=executor, on_phase=own)
        backup_public_text.log_failed_phases(record, what=f"restore {role} {body.run_id}")
        return record

    try:
        record = await job_runner.submit(kind=_PENDING_KIND, key=f"{role}:{body.run_id}",
                                         run=backup_public_text.guarded(
                                             run, what=f"restore {role} {body.run_id}",
                                             unknown_code="RESTORE_FAILED"))
    except JobConflictError as exc:
        raise HTTPException(status_code=409, detail={"code": "RESTORE_BUSY",
                                                     "message": str(exc)[:300]}) from exc
    warning = await _audit(request, session, reason="db_restore_swap_started", detail={
        "role": role, "backup_id": body.backup_id, "run_id": body.run_id, "job_id": record.job_id})
    result: dict[str, Any] = {"run_id": body.run_id, "job_id": record.job_id}
    if warning:
        result["audit_warning"] = warning
    return result


def _pending_record(role: str, run_id: str, job: Any) -> dict[str, Any]:
    """엔진 기록이 생기기 전(또는 그 전에 실패한) 실행의 표시용 기록. 정본이 아니다."""
    database = role_database(cast(BackupRole, role))
    phases: list[dict[str, Any]] = []
    state = "running"
    if job.state == "failed":
        state = "failed"
        # job 오류는 `<예외 형>: <코드>: <문구>`다(job_runner). 엔진 코드만 꺼내고 모르면 RESTORE_FAILED.
        match = _JOB_ERROR.match(job.error or "")
        code, message = (match.group(1), match.group(2) or "") if match else ("RESTORE_FAILED", "")
        phases.append({"name": "preflight", "status": "failed", "started_at": None,
                       "finished_at": None, "code": code[:64], "message": message[:200]})
    return {"run_id": run_id, "kind": "restore_swap", "role": role,
            "database": {"name": database, "oid": None}, "state": state, "phases": phases,
            "executor": "", "requester": None, "reason": "", "started_at": "",
            "finished_at": None, "pending": True}


@router.get("/{role}/runs/{run_id}")
def get_run(role: str, run_id: str) -> dict[str, Any]:
    _role(role)
    try:
        record = backup_engine.read_run(role, run_id)
    except Exception as exc:  # noqa: BLE001 - 어떤 실패도 원문은 로그에만 남긴다
        raise _http(exc, what=f"restore run {role} {run_id}") from exc
    if record is not None:
        return backup_public_text.public_run(record, request_id=_run_requests.get((role, run_id)))
    job = job_runner.latest(kind=_PENDING_KIND, key=f"{role}:{run_id}")
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "RUN_MISSING", "message": run_id})
    return _pending_record(role, run_id, job)


@router.get("/{role}/runs")
def get_runs(role: str) -> dict[str, Any]:
    _role(role)
    try:
        records = backup_engine.runs(role)
    except Exception as exc:  # noqa: BLE001 - 어떤 실패도 원문은 로그에만 남긴다
        raise _http(exc, what=f"restore runs {role}") from exc
    return {"runs": [backup_public_text.public_run(record, request_id=_run_requests.get((role, record["run_id"])))
                     for record in records]}


@router.post("/{role}/backups/{backup_id}/drill", status_code=202)
async def post_drill(
    role: str,
    backup_id: str,
    request: Request,
    session: Annotated[AdminSessionContext, Depends(require_operator)],
) -> dict[str, Any]:
    """scratch DB 복원 검증(항상 지운다). 옛 `rehearse-restore`를 대신한다."""
    _role(role)
    ctx = await asyncio.to_thread(_context, role)

    def run() -> dict[str, Any]:
        return backup_public_text.public_findings(
            backup_engine.drill(ctx, backup_id), what=f"restore drill {role}")

    try:
        record = await job_runner.submit(kind=_DRILL_KIND, key=role, run=backup_public_text.guarded(
            run, what=f"restore drill {role}", unknown_code="DRILL_FAILED"))
    except JobConflictError as exc:
        raise HTTPException(status_code=409, detail={"code": "DRILL_BUSY",
                                                     "message": str(exc)[:300]}) from exc
    result = record.to_json()
    warning = await _audit(request, session, reason="db_restore_drill_started",
                           detail={"role": role, "backup_id": backup_id, "job_id": record.job_id})
    if warning:
        result["audit_warning"] = warning
    return result


@router.get("/{role}/drills/{job_id}")
def get_drill(role: str, job_id: str) -> dict[str, Any]:
    _role(role)
    try:
        payload = job_runner.get(job_id, kind=_DRILL_KIND, key=role).to_json()
    except JobNotFoundError as exc:
        raise HTTPException(status_code=404, detail={"code": "DRILL_JOB_NOT_FOUND",
                                                     "message": job_id}) from exc
    if payload["error"]:
        # job 오류는 `<예외 형>: <코드>: <글>`이다. 예외 형은 사람이 읽을 글이 아니다.
        payload["error"] = payload["error"].removeprefix("BackupEngineError: ")
    return payload
