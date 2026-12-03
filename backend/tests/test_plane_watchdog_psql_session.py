"""plane watchdog의 오래 사는 psql 세션(`PsqlSession`)과 `StorageClient`의 세션 재사용.

질의마다 `docker exec … psql`을 새로 띄우던 것을 세션 하나로 바꿨다(호스트 fork 감축, `docs/plane-watchdog.md`).
여기서는 진짜 하위 프로세스(psql 흉내 Python 스크립트)로 framing·오류·시간 초과를 보고, 가짜 세션으로 재사용·재시도
규칙을 본다. 실제 psql 18 동작(질의 결과 즉시 출력, `\\echo`는 버퍼에 남음, `ON_ERROR_STOP` 종료 코드 3,
`\\set` 따옴표 왕복)은 2026-12-03 로컬 postgres:18 컨테이너로 확인했다(journal).
"""

from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from psql_session_fake import runner_client

from kor_travel_docker_manager.services import plane_watchdog_probe as pr

# psql 흉내: 줄 단위로 읽고, `SELECT '<값>';`이면 값을 한 줄 출력한다. `FAIL3`·`LOST2`는 psql의 SQL 오류(ON_ERROR_STOP)·
# 연결 유실 종료를, `HANG`은 끝나지 않는 질의를 흉내 낸다. 출력은 매 줄 flush한다(psql은 질의 결과를 바로 내보낸다).
_FAKE_PSQL = textwrap.dedent(
    """
    import sys, time
    for line in sys.stdin:
        line = line.rstrip("\\n")
        if line == "FAIL3":
            sys.stderr.write("ERROR:  canceling statement due to statement timeout\\n"); sys.stderr.flush(); sys.exit(3)
        if line == "LOST2":
            sys.stderr.write("server closed the connection unexpectedly\\n"); sys.stderr.flush(); sys.exit(2)
        if line == "HANG":
            time.sleep(60)
        if line.startswith("SELECT '") and line.endswith("';"):
            sys.stdout.write(line[len("SELECT '"):-2] + "\\n"); sys.stdout.flush()
    """
)


@pytest.fixture
def fake_psql(tmp_path: Path) -> list[str]:
    script = tmp_path / "fake_psql.py"
    script.write_text(_FAKE_PSQL, encoding="utf-8")
    return [sys.executable, "-I", str(script)]


def test_one_process_serves_many_queries(fake_psql):
    session = pr.PsqlSession(fake_psql)
    try:
        assert session.run("SELECT '{\"a\": 1}';\n", timeout=10) == '{"a": 1}\n'
        pid = session._process.pid
        for value in range(5):
            assert session.run(f"SELECT '{value}';\n", timeout=10).strip() == str(value)
        assert session._process.pid == pid and session.alive()
        # marker 앞의 여러 줄을 그대로 모은다.
        assert session.run("SELECT 'x';\nSELECT 'y';\n", timeout=10) == "x\ny\n"
    finally:
        session.close()
    assert not session.alive()


def test_sql_error_ends_the_session_as_a_probe_error(fake_psql):
    session = pr.PsqlSession(fake_psql)
    with pytest.raises(pr.ProbeError, match=r"exit 3\): ERROR:  canceling statement") as caught:
        session.run("FAIL3\n", timeout=10)
    assert not isinstance(caught.value, pr.SessionLost)
    assert not session.alive()


def test_lost_connection_is_session_lost(fake_psql):
    session = pr.PsqlSession(fake_psql)
    with pytest.raises(pr.SessionLost, match="exit 2"):
        session.run("LOST2\n", timeout=10)
    # 끝난 세션에 쓰기도 SessionLost다(다음 질의가 새 세션을 띄울 신호).
    with pytest.raises(pr.SessionLost):
        session.run("SELECT '1';\n", timeout=10)


def test_timeout_kills_the_session(fake_psql):
    session = pr.PsqlSession(fake_psql)
    with pytest.raises(pr.ProbeError, match="시간 안에"):
        session.run("HANG\n", timeout=0.5)
    assert not session.alive()


def test_psql_literal_escapes_backslash_and_quote():
    # psql 메타 명령의 작은따옴표 안에서 `\\`·`\\'`는 escape다 — JSON payload(따옴표·역슬래시)가 그대로 돌아온다(실측).
    assert pr._psql_literal('[{"a": "it\'s \\\\ x"}]') == "'[{\"a\": \"it\\'s \\\\\\\\ x\"}]'"
    with pytest.raises(pr.ProbeError):
        pr._psql_literal("a\nb")


def _discover(monkeypatch):
    monkeypatch.setattr(pr.standalone_backup, "_discover_admin_role", lambda container: "shared_admin")
    monkeypatch.setattr(pr.standalone_backup, "_discover_port", lambda container: 11000)


def test_storage_client_reuses_one_session(monkeypatch):
    _discover(monkeypatch)
    sessions: list = []
    client = runner_client(pr, lambda argv, **kw: subprocess.CompletedProcess(argv, 0, '{"running": 1}\n', ""),
                           sessions=sessions)
    for _ in range(4):
        assert client.running_runs("loc") == 1
    assert len(sessions) == 1
    # 비밀번호·DSN은 세션 argv에 없다.
    assert not any("password" in part.lower() for part in sessions[0].argv)
    client.close()
    assert sessions[0].closed


def test_storage_client_retries_a_reused_session_once_after_a_lost_connection(monkeypatch):
    _discover(monkeypatch)
    sessions: list = []
    codes = iter([0, 2, 0])

    def runner(argv, **kw):
        return subprocess.CompletedProcess(argv, next(codes), '{"running": 2}\n', "server closed the connection")

    client = runner_client(pr, runner, sessions=sessions)
    assert client.running_runs("loc") == 2
    # 쉬던 세션이 끊겼다(PG 재시작) — 측정 실패로 세지 않고 새 세션으로 한 번 더.
    assert client.running_runs("loc") == 2
    assert len(sessions) == 2 and sessions[0].closed and not sessions[1].closed


def test_storage_client_does_not_retry_sql_errors_or_a_fresh_session(monkeypatch):
    _discover(monkeypatch)
    sessions: list = []
    client = runner_client(pr, lambda argv, **kw: subprocess.CompletedProcess(argv, 2, "", "could not connect"),
                           sessions=sessions)
    with pytest.raises(pr.SessionLost):
        client.running_runs("loc")
    assert len(sessions) == 1  # 새로 띄운 세션의 실패는 진짜 실패다 — 다시 띄우지 않는다

    codes = iter([0, 3])
    sessions.clear()
    client = runner_client(pr, lambda argv, **kw: subprocess.CompletedProcess(
        argv, next(codes), '{"running": 0}\n', "ERROR:  canceling statement due to statement timeout"),
        sessions=sessions)
    assert client.running_runs("loc") == 0
    with pytest.raises(pr.ProbeError, match="statement timeout"):
        client.running_runs("loc")
    assert len(sessions) == 1  # SQL 오류(statement timeout)는 재시도로 부하를 두 배로 만들지 않는다


def test_storage_client_replaces_the_session_when_the_target_changes(monkeypatch):
    _discover(monkeypatch)
    sessions: list = []
    client = runner_client(pr, lambda argv, **kw: subprocess.CompletedProcess(argv, 0, '{"running": 0}\n', ""),
                           sessions=sessions)
    client.running_runs("loc")
    monkeypatch.setattr(client, "_discovered", None)
    monkeypatch.setattr(pr.standalone_backup, "_discover_port", lambda container: 11001)
    client.running_runs("loc")
    assert len(sessions) == 2 and sessions[0].closed
    assert "11001" in sessions[1].argv


def test_default_factory_is_the_real_session():
    client = pr.StorageClient(statement_timeout_seconds=7)
    assert client._session_factory is pr.PsqlSession


def test_variables_are_unset_before_the_marker(monkeypatch):
    # 세션이 이어지므로 `\set`한 변수는 같은 스크립트 안(marker 앞)에서 지운다 — 다음 질의가 이전 값을 읽지 못하게.
    _discover(monkeypatch)
    seen: list[str] = []

    def runner(argv, **kw):
        seen.append(kw["input"])
        return subprocess.CompletedProcess(argv, 0, '{"running": 0}\n', "")

    client = runner_client(pr, runner)
    client.running_runs("loc")
    script = seen[-1]
    assert script.startswith("\\set location 'loc'\n")
    assert script.endswith("COMMIT;\n\\unset location\n")


def test_a_dead_session_is_not_counted_as_reused(monkeypatch):
    # 죽은 세션을 새로 띄운 뒤의 끊김은 진짜 실패다 — 한 번 더 띄우지 않는다.
    _discover(monkeypatch)
    sessions: list = []
    codes = iter([0, 2, 2])

    def runner(argv, **kw):
        return subprocess.CompletedProcess(argv, next(codes), '{"running": 0}\n', "could not connect")

    client = runner_client(pr, runner, sessions=sessions)
    client.running_runs("loc")
    sessions[0].closed = True  # 쉬는 동안 docker exec가 끝났다(컨테이너 재생성)
    with pytest.raises(pr.SessionLost):
        client.running_runs("loc")
    assert len(sessions) == 2


def test_last_stderr_line_is_reported(fake_psql):
    session = pr.PsqlSession(fake_psql)
    with pytest.raises(pr.ProbeError, match="statement timeout"):
        session.run("FAIL3\n", timeout=10)


def test_close_does_not_wait_for_the_query_lock(monkeypatch):
    _discover(monkeypatch)
    sessions: list = []
    client = runner_client(pr, lambda argv, **kw: subprocess.CompletedProcess(argv, 0, '{"running": 0}\n', ""),
                           sessions=sessions)
    client.running_runs("loc")
    with client._session_lock:  # 질의가 도는 중
        client.close()
    assert sessions[0].closed and client._session is None
