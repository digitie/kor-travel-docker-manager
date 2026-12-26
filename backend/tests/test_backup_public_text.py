"""복원 화면에 보내는 글: 정해진 까닭은 그대로, 도구의 출력은 정해 둔 글로 바꾸고 로그에 남긴다."""

from __future__ import annotations

import ast
import logging
import re
import time
from pathlib import Path

import anyio.from_thread
import pytest
from test_api import client, login_client

from kor_travel_docker_manager.api import backup_restore
from kor_travel_docker_manager.services import backup_engine, backup_public_text
from kor_travel_docker_manager.services._common_backup.db_backup import BackupError
from kor_travel_docker_manager.services.job_runner import job_runner
from kor_travel_docker_manager.services.standalone_backup import (
    StandaloneBackupError,
    StandaloneBackupInProgressError,
)

_BACKUP = "20261217T030000Z-1a2b3c4d"
_RUN = "20261218T040000Z-00aa11bb"
_RAW = 'tool: connection to server at "db.internal" failed: hunter2-secret'
_SERVICES = Path(backup_engine.__file__).parent
_SOURCES = (_SERVICES / "_common_backup" / "db_backup.py", _SERVICES / "_common_backup" / "db_restore_swap.py",
            _SERVICES / "backup_engine.py")


@pytest.fixture(autouse=True)
def _engine(monkeypatch):
    class Context:
        writers = ("api",)
        role = "geo"

    job_runner.reset()
    backup_restore._run_requests.clear()
    monkeypatch.setattr(backup_engine.EngineContext, "for_role", classmethod(lambda cls, role, jobs=4: Context()))
    monkeypatch.setenv("KTDM_ADMIN_SESSION_ROLES", "admin")
    monkeypatch.setenv("KTDM_TEST_API_TOKEN", "hunter2-secret")
    login_client()
    # job은 POST를 처리한 loop의 task다. 요청들이 loop 하나를 함께 쓰게 한다(test_api `clean_job_runner`와 같은 까닭).
    with anyio.from_thread.start_blocking_portal(**client.async_backend) as portal:
        client.portal = portal
        try:
            yield
        finally:
            client.portal = None
    job_runner.reset()


def _code_literals(node: ast.AST) -> set[str]:
    return {inner.value for inner in ast.walk(node) if isinstance(inner, ast.Constant)
            and isinstance(inner.value, str) and re.fullmatch(r"[A-Z]+(_[A-Z]+)+", inner.value)}


def _codes() -> tuple[set[str], set[str]]:
    """소스에 적힌 오류 코드 전부와, 그중 도구의 출력이나 예외의 글을 싣는 것."""
    every: set[str] = set()
    raw: set[str] = set()
    for source in _SOURCES:
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if isinstance(node, ast.For):  # 코드를 변수로 넘기는 반복문
                every |= _code_literals(node.iter)
            if not isinstance(node, ast.Call):
                continue
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            literals = {arg.value for arg in node.args if isinstance(arg, ast.Constant) and isinstance(arg.value, str)}
            if name in ("_run", "_tool_failure"):
                raw |= literals
            elif name in ("BackupError", "BackupEngineError", "Finding") and (codes := _code_literals(node.args[0])):
                every |= codes
                # `type(exc).__name__`은 예외의 이름뿐이다. 그 밖에 exc를 문구에 넣으면 원문이다.
                named = {inner for arg in node.args[1:] for call in ast.walk(arg)
                         if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "type"
                         for inner in ast.walk(call)}
                if any(isinstance(inner, ast.Name) and inner.id == "exc" and inner not in named
                       for arg in node.args[1:] for inner in ast.walk(arg)):
                    raw |= codes
    return every | raw, raw


def test_every_engine_code_is_classified_by_where_its_text_comes_from():
    every, raw = _codes()
    assert {"WAL_RETENTION_RISK", "LOGICAL_SLOTS_PRESENT", "ACTIVE_SUBSCRIPTIONS", "PREPARED_XACTS_PRESENT"} <= every
    assert {"SQL_FAILED", "TOC_UNREADABLE", "RESTORE_FAILED", "TOOL_MISSING", "WRITER_NOT_LOCAL"} <= raw
    assert raw <= backup_public_text.RAW_CODE_TEXT.keys()
    assert not backup_public_text.AUTHORED_CODES & backup_public_text.RAW_CODE_TEXT.keys()
    assert every <= backup_public_text.AUTHORED_CODES | backup_public_text.RAW_CODE_TEXT.keys()


def _findings() -> dict:
    return {"findings": [
        {"code": "INSUFFICIENT_SPACE", "blocking": True, "message": "데이터 디렉터리 공간이 부족합니다"},
        {"code": "SQL_FAILED", "blocking": True, "message": _RAW},
        {"code": "BRAND_NEW", "blocking": True, "message": _RAW},
    ]}


def _assert_hidden(findings: list[dict], request_id: str, caplog) -> None:
    assert findings[0] == {"code": "INSUFFICIENT_SPACE", "blocking": True,
                           "message": "데이터 디렉터리 공간이 부족합니다"}
    assert [item["code"] for item in findings] == ["INSUFFICIENT_SPACE", "SQL_FAILED", "BRAND_NEW"]
    assert findings[1]["message"] == ("DB에서 확인하거나 실행하는 데 실패했습니다. 자세한 원인은 "
                                      f"서버 로그에서 이 요청 번호로 찾으세요: {request_id}")
    assert request_id in findings[2]["message"]
    logged = [record.getMessage() for record in caplog.records if "db.internal" in record.getMessage()]
    assert len(logged) == 2 and "SQL_FAILED" in logged[0]
    assert "hunter2-secret" not in caplog.text


def _wait(path: str) -> dict:
    deadline = time.time() + 5
    while time.time() < deadline:
        body = client.get(path).json()
        if body["state"] != "running":
            return body
        time.sleep(0.02)
    raise AssertionError("작업이 끝나지 않았다")


def _wait_job(state: str) -> None:
    deadline = time.time() + 5
    while time.time() < deadline:
        job = job_runner.latest(kind="db_restore_swap", key=f"geo:{_RUN}")
        if job is not None and job.state == state:
            return
        time.sleep(0.02)
    raise AssertionError("작업이 끝나지 않았다")


@pytest.mark.parametrize(("path", "function", "known_status", "unknown_status"), [
    ("backups", "list_engine_backups", 503, 503),
    ("geo/legacy-candidates", "legacy_candidates", 503, 503),
    (f"geo/backups/{_BACKUP}/plan", "plan_json", 409, 500),
    (f"geo/runs/{_RUN}", "read_run", 409, 500),
    ("geo/runs", "runs", 409, 500),
])
@pytest.mark.parametrize("error", [StandaloneBackupError(_RAW), BackupError("SQL_FAILED", _RAW), OSError(_RAW)])
def test_every_read_hides_the_exception_text(
    monkeypatch, caplog, path, function, known_status, unknown_status, error,
):
    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(backup_engine, function, fail)
    response = client.get(f"/api/v1/backup-engine/{path}")
    assert response.status_code == (unknown_status if isinstance(error, OSError) else known_status)
    assert response.json()["detail"]["code"] and response.headers["X-Request-ID"] in response.json()["detail"]["message"]
    assert "db.internal" not in response.text
    assert "db.internal" in caplog.text and "hunter2-secret" not in caplog.text


def test_manager_errors_keep_the_reason_and_are_not_cut_before_redaction():
    busy = backup_engine.engine_error(StandaloneBackupInProgressError("another backup is already running for this role"))
    assert (busy.code, busy.message) == ("ROLE_BUSY", "같은 역할의 다른 작업이 진행 중입니다")
    assert backup_engine.engine_error(StandaloneBackupError("x" * 295 + "hunter2-secret")).message.endswith("hunter2-secret")


def test_plan_keeps_authored_reasons_and_hides_tool_output(monkeypatch, caplog):
    monkeypatch.setattr(backup_engine, "plan_json", lambda ctx, backup_id, run_id=None: _findings())
    with caplog.at_level(logging.WARNING):
        response = client.get(f"/api/v1/backup-engine/geo/backups/{_BACKUP}/plan")
    assert "db.internal" not in response.text
    _assert_hidden(response.json()["findings"], response.headers["X-Request-ID"], caplog)


def test_plan_failure_hides_tool_output(monkeypatch, caplog):
    def fail(ctx, backup_id, run_id=None):
        raise backup_engine.BackupEngineError("SQL_FAILED", _RAW)

    monkeypatch.setattr(backup_engine, "plan_json", fail)
    response = client.get(f"/api/v1/backup-engine/geo/backups/{_BACKUP}/plan")
    assert response.status_code == 409 and response.json()["detail"]["code"] == "SQL_FAILED"
    assert "db.internal" not in response.text and response.headers["X-Request-ID"] in response.text
    assert "db.internal" in caplog.text and "hunter2-secret" not in caplog.text


def test_drill_result_points_to_the_request_that_started_it(monkeypatch, caplog):
    monkeypatch.setattr(backup_engine, "drill", lambda ctx, backup_id: {"ok": False, **_findings()})
    started = client.post(f"/api/v1/backup-engine/geo/backups/{_BACKUP}/drill")
    body = _wait(f"/api/v1/backup-engine/geo/drills/{started.json()['job_id']}")
    assert "db.internal" not in str(body) and "request_id" not in body
    _assert_hidden(body["result"]["findings"], started.headers["X-Request-ID"], caplog)


@pytest.mark.parametrize(("error", "shown"), [
    (backup_engine.BackupEngineError("WRITER_NOT_LOCAL", _RAW), "WRITER_NOT_LOCAL: 복원 동안 멈출 컨테이너가"),
    (ValueError(_RAW), "DRILL_FAILED: 작업이 실패했습니다."),
    (backup_engine.BackupEngineError("ROLE_BUSY", "같은 역할의 다른 작업이 진행 중입니다"),
     "ROLE_BUSY: 같은 역할의 다른 작업이 진행 중입니다"),
])
def test_drill_failure_hides_the_exception_text(monkeypatch, caplog, error, shown):
    def fail(ctx, backup_id):
        raise error

    monkeypatch.setattr(backup_engine, "drill", fail)
    started = client.post(f"/api/v1/backup-engine/geo/backups/{_BACKUP}/drill")
    body = _wait(f"/api/v1/backup-engine/geo/drills/{started.json()['job_id']}")
    assert body["state"] == "failed" and body["error"].startswith(shown)
    assert "db.internal" not in body["error"] and "hunter2-secret" not in caplog.text
    if "ROLE_BUSY" not in shown:
        assert started.headers["X-Request-ID"] in body["error"] and "db.internal" in caplog.text


def test_run_phases_keep_reasons_and_hide_tool_output(monkeypatch, caplog):
    record = {"run_id": _RUN, "state": "failed", "phases": [
        {"name": "preflight", "status": "done", "code": None, "message": ""},
        {"name": "restoring", "status": "failed", "code": "RESTORE_FAILED", "message": _RAW},
        {"name": "draining", "status": "failed", "code": "DRAIN_TIMEOUT", "message": "세션이 남아 있습니다"},
    ]}
    created: list[str] = []

    def execute(ctx, backup_id, *, on_phase, **kwargs):
        if created:
            raise backup_engine.BackupEngineError("RUN_EXISTS", "같은 run_id의 실행 기록이 이미 있습니다")
        created.append(backup_id)
        on_phase(record["phases"][0])
        return record

    monkeypatch.setattr(backup_engine, "execute_restore", execute)
    monkeypatch.setattr(backup_engine, "read_run", lambda role, run_id: record)
    monkeypatch.setattr(backup_engine, "runs", lambda role: [record])
    path = f"/api/v1/backup-engine/geo/runs/{_RUN}"

    # 이 프로세스가 시작한 실행이 아니면 요청 번호를 모른다.
    assert client.get(path).json()["phases"][1]["message"] == (
        "복원 작업이 실패했습니다. 자세한 원인은 서버의 실행 기록에서 확인하세요.")
    body = {"backup_id": _BACKUP, "run_id": _RUN, "plan_digest": "d" * 64, "confirm": "RESTORE x",
            "reason": "장애 복구 시험"}
    started = client.post("/api/v1/backup-engine/geo/restore", json=body)
    _wait_job("succeeded")
    # 같은 run_id로 다시 보내도 단계의 요청 번호는 기록을 만든 첫 요청의 것이다. 원문은 그 번호로 로그에 있다.
    client.post("/api/v1/backup-engine/geo/restore", json=body)
    _wait_job("failed")
    phases = client.get(path).json()["phases"]
    assert [phase["message"] for phase in phases] == [
        "", f"복원 작업이 실패했습니다. 자세한 원인은 서버 로그에서 이 요청 번호로 찾으세요: {started.headers['X-Request-ID']}",
        "세션이 남아 있습니다"]
    assert "db.internal" in caplog.text and "hunter2-secret" not in caplog.text
    assert "db.internal" not in client.get("/api/v1/backup-engine/geo/runs").text


def test_failure_before_the_run_record_hides_tool_output(monkeypatch, caplog):
    def fail(ctx, backup_id, **kwargs):
        raise backup_engine.BackupEngineError("MANAGER_BACKUP_ERROR", _RAW)

    monkeypatch.setattr(backup_engine, "execute_restore", fail)
    monkeypatch.setattr(backup_engine, "read_run", lambda role, run_id: None)
    started = client.post("/api/v1/backup-engine/geo/restore", json={
        "backup_id": _BACKUP, "run_id": _RUN, "plan_digest": "d" * 64, "confirm": "RESTORE x", "reason": "장애 복구 시험"})
    phase = _wait(f"/api/v1/backup-engine/geo/runs/{_RUN}")["phases"][0]
    assert phase["code"] == "MANAGER_BACKUP_ERROR"
    assert "db.internal" not in phase["message"] and started.headers["X-Request-ID"] in phase["message"]
    assert "db.internal" in caplog.text
