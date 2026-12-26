"""백업 엔진 결과에서 화면에 보일 글을 고른다.

정해진 까닭(공간 부족, 체크섬 불일치 등)은 그대로 보낸다. `pg_restore`·`psql` 같은 도구의 출력이 섞일 수 있는 코드는
정해 둔 글로 바꾸고, 원문은 비밀값을 가려 서버 로그에 남긴다. 로그 줄에는 요청 번호가 붙으므로 화면의 번호로 찾는다.
어느 코드가 도구의 출력을 싣는지는 `test_backup_public_text.py`가 엔진 소스와 대조한다.
"""

from __future__ import annotations

import logging
import traceback
from collections.abc import Callable, Iterable
from typing import Any

from kor_travel_docker_manager.services._common.request_id import current_request_id
from kor_travel_docker_manager.services.backup_engine import BackupEngineError
from kor_travel_docker_manager.services.compose_service import get_env_path
from kor_travel_docker_manager.services.secret_scrub import scrub_failure_text

logger = logging.getLogger(__name__)

#: 문구가 엔진과 Manager의 소스에 적힌 글(과 이름·개수)뿐인 코드. 여기 없는 코드의 문구는 화면에 보내지 않는다.
AUTHORED_CODES = frozenset({
    "ACL_GRANTOR_FLATTENED", "ACTIVE_SUBSCRIPTIONS", "ARTIFACT_MODE", "ARTIFACT_UNREADABLE", "ARTIFACT_UNTRUSTED",
    "BACKUP_ROOT_UNREADABLE", "CHECKSUM_MISMATCH", "CLIENT_TOO_OLD", "CONFIG_INVALID", "CONFIRM_MISMATCH", "DOCKER_FAILED", "DRAIN_FAILED",
    "DRAIN_TIMEOUT", "FORMAT_UNSUPPORTED", "HOOK_FAILED", "INSECURE_PASSWORD", "INSTANCE_BUSY",
    "INSUFFICIENT_PRIVILEGE", "INSUFFICIENT_SPACE", "LOCALE_MISMATCH", "LOCK_LOST", "LOCK_UNAVAILABLE",
    "LOGICAL_SLOTS_PRESENT", "MANIFEST_INVALID", "MANIFEST_UNSUPPORTED", "NAME_INVALID", "NAME_TAKEN",
    "NO_OWNER_DUMP", "OUTPUT_HOOK_FAILED", "OUTPUT_HOOK_MISSING", "PG_MAJOR_DOWNGRADE", "PG_MAJOR_UPGRADE",
    "PLAN_BLOCKED", "PLAN_CHANGED", "POSTGIS_MISMATCH", "PREPARED_XACTS_PRESENT", "REASON_INVALID",
    "RESTORE_INCOMPLETE", "RESTORE_UNRESOLVED", "ROLE_BUSY", "ROLE_MISMATCH", "ROLE_MISSING", "ROLE_UNKNOWN",
    "RUN_EXISTS", "RUN_LATCHED", "RUN_MISSING", "RUN_STATE", "SCHEMA_REVISION_DIFFERS", "SMOKE_FAILED",
    "SOURCE_CHANGED", "SOURCE_INSTANCE_DIFFERS", "TARGET_MISSING", "TOC_MISMATCH", "TOC_TOOL_CHANGED", "TOOL_PATH",
    "TOO_MANY_FILES", "UNDRAIN_FAILED", "UNTRUSTED_ARTIFACT", "VALIDATION_FAILED", "WAL_RETENTION_RISK",
    "WRITERS_UNCONFIGURED", "WRITES_AFTER_SWAP",
})

#: 도구의 출력이나 다른 예외의 글이 섞일 수 있는 코드. 무엇이 막았는지는 이 글로 알린다.
RAW_CODE_TEXT = {
    "DUMP_FAILED": "덤프를 만들지 못했습니다.",
    "MANAGER_BACKUP_ERROR": "백업 설정을 확인하지 못했거나 같은 역할의 다른 백업 작업이 진행 중입니다.",
    "RESTORE_FAILED": "복원 작업이 실패했습니다.",
    "SQL_FAILED": "DB에서 확인하거나 실행하는 데 실패했습니다.",
    "TOC_UNREADABLE": "백업 파일의 목차를 읽지 못했습니다.",
    "TOOL_MISSING": "PostgreSQL 도구를 실행하지 못했습니다.",
    "WRITER_NOT_LOCAL": "복원 동안 멈출 컨테이너가 이 서버의 것인지 확인하지 못했습니다.",
}
_UNKNOWN_TEXT = "작업이 실패했습니다."


def public_text(code: str | None, message: str, *, request_id: str | None) -> str:
    """화면에 보일 글. 정해진 까닭은 그대로, 그 밖은 정해 둔 글과 로그를 찾을 요청 번호."""
    if not message or code in AUTHORED_CODES:
        return message
    where = (f"서버 로그에서 요청 번호 {request_id}로 찾으세요." if request_id
             else "서버의 실행 기록에서 확인하세요.")
    return f"{RAW_CODE_TEXT.get(code or '', _UNKNOWN_TEXT)} 자세한 원인은 {where}"


def log_hidden(code: str | None, message: str, *, what: str) -> None:
    """화면에 보이지 않는 원문을 비밀값을 가려 남긴다. 요청 번호는 로그 형식이 붙인다."""
    if message and code not in AUTHORED_CODES:
        logger.warning("%s failed (%s): %s", what, code, scrub_failure_text(message, get_env_path()))


def public_error(exc: Exception, *, what: str, unknown_code: str) -> BackupEngineError:
    """실패를 로그에 남기고 화면에 보내도 되는 오류로 바꾼다. 요청이나 그 요청이 시작한 job 안에서 부른다."""
    if isinstance(exc, BackupEngineError):
        code, message = exc.code, exc.message
    else:
        code, message = unknown_code, "".join(traceback.format_exception(exc))
    log_hidden(code, message, what=what)
    return BackupEngineError(code, public_text(code, message, request_id=current_request_id()))


def _public_items(items: Iterable[dict[str, Any]], request_id: str | None) -> list[dict[str, Any]]:
    return [{**item, "message": public_text(item.get("code"), item.get("message") or "", request_id=request_id)}
            for item in items]


def public_findings(result: dict[str, Any], *, what: str) -> dict[str, Any]:
    """계획·복원 검증 결과의 점검 항목. 결과를 만든 요청 안에서 한 번 부른다(원문을 로그에 남긴다)."""
    findings = result.get("findings")
    if not findings:
        return result
    for item in findings:
        log_hidden(item.get("code"), item.get("message") or "", what=what)
    return {**result, "findings": _public_items(findings, current_request_id())}


def log_failed_phases(record: dict[str, Any], *, what: str) -> None:
    for phase in record.get("phases") or ():
        log_hidden(phase.get("code"), phase.get("message") or "", what=f"{what} {phase.get('name')}")


def public_run(record: dict[str, Any], *, request_id: str | None) -> dict[str, Any]:
    """실행 기록의 단계 문구. 조회마다 부르므로 로그는 남기지 않는다. `request_id`는 복원을 시작한 요청의 번호다."""
    phases = record.get("phases")
    return {**record, "phases": _public_items(phases, request_id)} if phases else record


def guarded(run: Callable[[], dict[str, Any]], *, what: str, unknown_code: str) -> Callable[[], dict[str, Any]]:
    """job의 실패 원문이 job 기록을 거쳐 화면에 나가지 않게 한다."""

    def wrapped() -> dict[str, Any]:
        try:
            return run()
        except Exception as exc:  # noqa: BLE001 - 어떤 실패도 원문은 로그에만 남긴다
            public = public_error(exc, what=what, unknown_code=unknown_code)
        raise public

    return wrapped
