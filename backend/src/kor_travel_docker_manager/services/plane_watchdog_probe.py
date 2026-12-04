"""수집 감시의 측정(probe) — 판정하지 않는다.

- Dagster storage(공용 PostgreSQL의 `dagster_shared`)를 오래 사는 `docker exec -i … psql` 세션 하나로
  **읽기 전용 트랜잭션**(`BEGIN READ ONLY`, statement·lock timeout)에서 질의한다(질의마다 exec하지 않는다 —
  `PsqlSession`). 비밀번호·DSN을 읽지 않는다 — 컨테이너 안 local socket과 `POSTGRES_USER`만 쓴다(백업
  primitive와 같은 경로).
- 호스트의 디스크(statvfs), IO 압력(PSI), Dagster 컨테이너 프로세스의 열린 fd 수와 nofile 한도
  (`/proc`, Manager는 root로 돈다)를 읽는다.
- Map Valkey(registry role `map-valkey`)의 메모리(`INFO memory`)와 상태 키 orphan 수(읽기 전용 Lua `EVAL_RO`)를
  `docker exec … valkey-cli`로 읽는다(비밀번호는 컨테이너 env — Manager가 읽지 않는다).

질의는 모두 Dagster 인덱스를 탄다(2026-11-24 두 호스트 실측, `docs/plane-watchdog.md`):
instigator별 마지막 tick은 `idx_tick_selector_timestamp` 역방향 1행, 종료 run 증분은
`idx_run_range(status, update_timestamp)`, run의 location·schedule tag는 `idx_run_tags_run_idx`,
schedule tag 역조회는 `idx_run_tags(key, value)`.
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import os
import queue
import re
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kor_travel_docker_manager.services import standalone_backup

Runner = Callable[..., subprocess.CompletedProcess]

_APPLICATION_NAME = "ktdm-plane-watchdog"
_DISCOVERY_TTL_SECONDS = 600.0
_DOCKER_TIMEOUT_SECONDS = 20


class ProbeError(Exception):
    """측정 실패. 메시지는 화면·로그로 가므로 비밀을 담지 않는다."""


class SessionLost(ProbeError):
    """psql 세션이 질의 전에 이미 끊겨 있었다(쓰기 실패, 또는 연결 유실로 psql 종료 코드 2). 새 세션으로 한 번 더 해 볼 수 있다."""


@dataclass(frozen=True)
class Instigator:
    selector: str
    type: str  # SCHEDULE | SENSOR
    status: str  # RUNNING | STOPPED | DECLARED_IN_CODE
    name: str
    location: str
    cron: str | None
    min_interval: float | None
    last_tick: float | None  # epoch 초(UTC)
    #: 최근 tick(최신 먼저, 최대 5개): (epoch 초, status, 오류 메시지 요약)
    recent_ticks: tuple[tuple[float, str, str], ...] = ()


@dataclass(frozen=True)
class RunRecord:
    run_id: str
    job: str
    location: str
    schedule: str | None
    status: str
    created: float
    updated: float
    never_started: bool


@dataclass(frozen=True)
class TaggedRun:
    """종료 run 하나와 그 run에 붙은 태그 하나의 값(없으면 ``None``)."""

    record: RunRecord
    tag: str | None
    #: 재시도로 만든 run(`dagster/parent_run_id` 또는 `kortravelcommon/infra_retry_parent`)이면 부모 run id.
    #: 재시도 run은 부모의 비-`dagster/` 태그를 물려받으므로 그 태그가 자기 판정인지 알 수 없다.
    retry_of: str | None = None


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def instigator_from_row(row: Mapping[str, Any]) -> Instigator:
    ticks: list[tuple[float, str, str]] = []
    for tick in row.get("recent_ticks") or []:
        at = _number(tick.get("at")) if isinstance(tick, Mapping) else None
        if at is not None:
            ticks.append((at, str(tick.get("status") or ""), str(tick.get("error") or "")))
    ticks.sort(key=lambda item: item[0], reverse=True)
    last_tick = _number(row.get("last_tick"))
    if last_tick is None and ticks:
        last_tick = ticks[0][0]
    return Instigator(
        selector=str(row.get("selector") or ""),
        type=str(row.get("type") or ""),
        status=str(row.get("status") or ""),
        name=str(row.get("name") or ""),
        location=str(row.get("location") or ""),
        cron=row.get("cron") if isinstance(row.get("cron"), str) else None,
        min_interval=_number(row.get("min_interval")),
        last_tick=last_tick,
        recent_ticks=tuple(ticks),
    )


def run_from_row(row: Mapping[str, Any]) -> RunRecord:
    return RunRecord(
        run_id=str(row["run_id"]),
        job=str(row.get("job") or ""),
        location=str(row.get("location") or ""),
        schedule=row.get("schedule") if isinstance(row.get("schedule"), str) else None,
        status=str(row.get("status") or ""),
        created=float(row["created"]),
        updated=float(row["updated"]),
        never_started=bool(row.get("never_started")),
    )


# ---------------------------------------------------------------------------
# storage 질의
# ---------------------------------------------------------------------------

_INSTIGATORS_SQL = """
SELECT coalesce(jsonb_agg(x), '[]'::jsonb) FROM (
  SELECT i.selector_id AS selector,
         i.instigator_type AS type,
         i.status,
         b.body -> 'origin' ->> 'job_name' AS name,
         b.body -> 'origin' -> 'external_repository_origin'
                -> 'repository_location_origin' ->> 'location_name' AS location,
         b.body -> 'job_specific_data' ->> 'cron_schedule' AS cron,
         b.body -> 'job_specific_data' ->> 'min_interval' AS min_interval,
         (SELECT coalesce(jsonb_agg(jsonb_build_object(
                    'at', extract(epoch FROM t."timestamp"),
                    'status', t.status,
                    'error', left(concat_ws(' | ',
                        t.tick_body::json -> 'error' ->> 'message',
                        t.tick_body::json -> 'error' -> 'cause' ->> 'message'), 400))
                  ORDER BY t."timestamp" DESC), '[]'::jsonb)
            FROM (SELECT j."timestamp", j.status, j.tick_body FROM job_ticks j
                  WHERE j.selector_id = i.selector_id
                  ORDER BY j."timestamp" DESC LIMIT 5) t) AS recent_ticks
  FROM instigators i
  CROSS JOIN LATERAL (SELECT i.instigator_body::json AS body) b
) x;
"""

# Dagster는 timestamp without time zone에 UTC를 쓴다. extract(epoch)은 그 명목값을 UTC로 센다.
_RUN_COLUMNS = """
  r.run_id, r.pipeline_name AS job, r.status,
  extract(epoch FROM r.create_timestamp) AS created,
  extract(epoch FROM r.update_timestamp) AS updated,
  (r.start_time IS NULL) AS never_started,
  (SELECT t.value FROM run_tags t WHERE t.run_id = r.run_id
     AND t.key = 'dagster/code_location' LIMIT 1) AS location,
  (SELECT t.value FROM run_tags t WHERE t.run_id = r.run_id
     AND t.key = 'dagster/schedule_name' LIMIT 1) AS schedule
"""

_RUNS_SINCE_SQL = f"""
SELECT coalesce(jsonb_agg(x), '[]'::jsonb) FROM (
  SELECT {_RUN_COLUMNS}
  FROM runs r
  WHERE r.status IN ('SUCCESS', 'FAILURE', 'CANCELED')
    AND r.update_timestamp >= (to_timestamp(:'since'::double precision) AT TIME ZONE 'UTC')
) x;
"""

# 긴 주기 schedule(창이 증분 feed보다 긴 것)만, 6시간에 한 번 읽는다. schedule tag의 가장 최근 run으로
# 그 schedule의 job을 찾고(`idx_run_tags(key, value)`), 그 job의 같은 location 최근 종료 run을 읽는다
# (`idx_runs_by_job(pipeline_name, id)` 역방향). 수동·요청 실행의 성공도 성공으로 센다 — schedule tag가
# 붙은 run만 보면 11-16 수동 성공이 있는 MCST job을 "3주기 성공 없음"으로 잘못 울린다(2026-11-24 실측).
_SCHEDULE_RUNS_SQL = f"""
SELECT coalesce(jsonb_agg(x), '[]'::jsonb) FROM (
  SELECT s.location AS want_location, s.schedule AS want_schedule, picked.*
  FROM json_to_recordset(:'schedules'::json) AS s(location text, schedule text)
  CROSS JOIN LATERAL (
    SELECT c.pipeline_name FROM (
      SELECT r0.pipeline_name,
             (SELECT l.value FROM run_tags l WHERE l.run_id = r0.run_id
                AND l.key = 'dagster/code_location' LIMIT 1) AS location
      FROM run_tags st JOIN runs r0 ON r0.run_id = st.run_id
      WHERE st.key = 'dagster/schedule_name' AND st.value = s.schedule
      ORDER BY r0.id DESC
      LIMIT 20
    ) c
    WHERE c.location = s.location
    LIMIT 1
  ) j
  CROSS JOIN LATERAL (
    SELECT c.* FROM (
      SELECT {_RUN_COLUMNS}
      FROM runs r
      WHERE r.pipeline_name = j.pipeline_name
        AND r.status IN ('SUCCESS', 'FAILURE', 'CANCELED')
      ORDER BY r.id DESC
      LIMIT 30
    ) c
    WHERE c.location = s.location
    LIMIT :limit
  ) picked
) x;
"""
# location 거르기를 EXISTS 대신 바깥에서 한다. odroid에서 EXISTS가 location tag 1.5만 행의 semi-join으로
# 풀려 22.6초가 걸렸다(2026-11-24 EXPLAIN, load 23). 위 모양은 job 인덱스 역방향 30행만 읽는다.

# job 하나의 최근 종료 run과 그 run의 태그 하나(매 평가). 위와 같은 모양 — job의 최근 종료 run 30행을 읽고
# location은 바깥에서 거른다. `since`(판정 창의 시작) 하한이 있어 job이 며칠 멈춰도 읽는 범위가 창 안의 종료 run으로
# 묶인다. 2026-11-24 실측(창 2시간): odroid `idx_run_range` 81행 → 12행 51 ms, n150(그 job이 10-14 이후 없음)
# `idx_run_range` 0행 0.7 ms. 하한이 없을 때는 odroid가 `runs_pkey` 역방향으로 job이 멈춘 뒤 쌓인 run을 전부 거슬렀다.
_TAGGED_JOB_RUNS_SQL = f"""
SELECT coalesce(jsonb_agg(x ORDER BY x.created DESC), '[]'::jsonb) FROM (
  SELECT c.* FROM (
    SELECT {_RUN_COLUMNS},
      (SELECT t.value FROM run_tags t WHERE t.run_id = r.run_id
         AND t.key = :'tag_key' LIMIT 1) AS tag_value,
      (SELECT t.value FROM run_tags t WHERE t.run_id = r.run_id
         AND t.key IN ('dagster/parent_run_id', 'kortravelcommon/infra_retry_parent') LIMIT 1) AS retry_of
    FROM runs r
    WHERE r.pipeline_name = :'job'
      AND r.status IN ('SUCCESS', 'FAILURE', 'CANCELED')
      AND r.update_timestamp >= (to_timestamp(:'since'::double precision) AT TIME ZONE 'UTC')
    ORDER BY r.id DESC
    LIMIT 30
  ) c
  WHERE c.location = :'location'
  LIMIT :limit
) x;
"""


# location 하나의 실행 중 run 수(자동 재시작 직전 1회). `idx_run_range(status, …)`의 status 앞부분 — 실행 중 run은 몇 개뿐이다.
_RUNNING_RUNS_SQL = """
SELECT jsonb_build_object('running', count(*)) FROM runs r
WHERE r.status IN ('STARTING', 'STARTED', 'CANCELING')
  AND EXISTS (SELECT 1 FROM run_tags t WHERE t.run_id = r.run_id
                AND t.key = 'dagster/code_location' AND t.value = :'location');
"""


#: storage DB를 소유한 role(= 공용 Dagster role, db-init이 owner를 확인한다)의 client 연결 수와 한도, instance 전체 자리.
#: role 이름을 설정에 다시 적지 않고 DB owner에서 유도한다. CONNECTION LIMIT은 일반 client 연결만 센다(PostgreSQL 문서 —
#: background worker·prepared transaction은 세지 않는다) — 그래서 `backend_type = 'client backend'`만 센다. role은 이름이 아니라
#: OID(`usesysid`)로 맞춘다. owner가 superuser면 측정 실패로 본다(한도가 걸리지 않는 role이다).
_ROLE_CONNECTIONS_SQL = """
SELECT jsonb_build_object(
  'role', r.rolname,
  'superuser', r.rolsuper,
  'limit', r.rolconnlimit,
  'connections', (SELECT count(*) FROM pg_stat_activity a
                   WHERE a.usesysid = r.oid AND a.backend_type = 'client backend'),
  'client_connections', (SELECT count(*) FROM pg_stat_activity a WHERE a.backend_type = 'client backend'),
  'max_connections', current_setting('max_connections')::int,
  'reserved_connections', current_setting('superuser_reserved_connections')::int
                          + COALESCE(current_setting('reserved_connections', true)::int, 0))
FROM pg_database d JOIN pg_roles r ON r.oid = d.datdba
WHERE d.datname = current_database();
"""


@dataclass(frozen=True)
class RoleConnections:
    """공용 Dagster role의 연결 수 관측 한 번."""

    role: str
    connections: int
    #: `pg_roles.rolconnlimit` — -1이면 한도 없음.
    limit: int
    #: instance 전체 client 연결 수(모든 role, superuser 포함).
    client_connections: int
    max_connections: int
    #: superuser_reserved_connections + reserved_connections — 일반 role이 쓸 수 없는 자리.
    reserved_connections: int

    @property
    def capacity(self) -> int:
        """일반 role이 쓸 수 있는 instance 자리."""

        return self.max_connections - self.reserved_connections

    @property
    def effective_limit(self) -> int:
        """비율의 분모 — role 한도, 한도가 없으면 instance 자리."""

        return self.limit if self.limit >= 0 else self.capacity

    @property
    def ratio(self) -> float | None:
        return self.connections / self.effective_limit if self.effective_limit > 0 else None


def role_connections_from_row(row: Mapping[str, Any]) -> RoleConnections:
    def integer(key: str) -> int:
        value = row[key]
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(key)
        return value

    role = row["role"]
    if not isinstance(role, str) or not role:
        raise ValueError("role")
    return RoleConnections(
        role=role, connections=integer("connections"), limit=integer("limit"),
        client_connections=integer("client_connections"), max_connections=integer("max_connections"),
        reserved_connections=integer("reserved_connections"),
    )


@dataclass(frozen=True)
class StorageTarget:
    container: str
    database: str


def storage_target() -> StorageTarget:
    """백업 role 표(`dagster_shared`)를 정본으로 쓴다 — 컨테이너·DB 이름을 여기 다시 적지 않는다."""

    env_name, default_container, database = standalone_backup._ROLE_CONFIG["dagster_shared"]
    container = (os.environ.get(env_name, "").strip() if env_name else "") or default_container
    return StorageTarget(container=container, database=database)


class PsqlSession:
    """`docker exec -i … psql` **하나**를 띄워 두고 질의를 차례로 보낸다 — PostgreSQL 연결 하나를 재사용한다.

    질의마다 `docker exec`를 새로 띄우면 docker CLI·runc exec·shim·psql·backend fork·인증이 매번 든다. 감시는
    n150 Manager backend에서 n150 plane만 보므로 줄어드는 것은 n150 호스트의 fork다(odroid 포화와는 무관하다).
    세션은 그 비용을 한 번만 낸다. 비밀번호·DSN은 여전히 읽지 않는다 —
    같은 컨테이너 안 local socket과 `POSTGRES_USER`다.

    framing: 스크립트 뒤에 `SELECT '<marker>';`를 붙이고 그 줄이 나올 때까지 stdout을 읽는다(질의 결과는 psql이
    곧바로 내보낸다 — `\\echo`는 다음 질의까지 버퍼에 남으므로 쓰지 않는다). `ON_ERROR_STOP=1`이라 SQL 오류는
    psql을 종료 코드 3으로 끝낸다 — 그 세션은 버리고 다음 질의가 새로 띄운다(열린 트랜잭션이 남지 않는다).
    """

    def __init__(self, argv: Sequence[str], *, popen: Callable[..., Any] = subprocess.Popen) -> None:
        self.argv = tuple(argv)
        self._process = popen(
            list(self.argv), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", cwd="/",
        )
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._stderr: deque[str] = deque(maxlen=20)
        threading.Thread(target=self._pump_stdout, name="watchdog-psql-out", daemon=True).start()
        self._stderr_thread = threading.Thread(target=self._pump_stderr, name="watchdog-psql-err", daemon=True)
        self._stderr_thread.start()

    def _pump_stdout(self) -> None:
        try:
            for line in self._process.stdout:
                self._lines.put(line)
        finally:
            self._lines.put(None)

    def _pump_stderr(self) -> None:
        for line in self._process.stderr:
            self._stderr.append(line)

    def alive(self) -> bool:
        return self._process.poll() is None

    def run(self, script: str, *, timeout: float) -> str:
        """스크립트를 보내고 marker 앞까지의 stdout을 돌려준다. 실패하면 세션을 닫고 ProbeError."""

        marker = f"__ktdm_end_{os.urandom(8).hex()}__"
        try:
            self._process.stdin.write(f"{script}SELECT '{marker}';\n")
            self._process.stdin.flush()
        except (BrokenPipeError, OSError, ValueError) as exc:
            self.close()
            raise SessionLost("storage 세션이 닫혀 있습니다.") from exc
        deadline = time.monotonic() + timeout
        out: list[str] = []
        while True:
            remaining = deadline - time.monotonic()
            try:
                line = self._lines.get(timeout=max(remaining, 0.0)) if remaining > 0 else self._lines.get_nowait()
            except queue.Empty:
                self.close()
                raise ProbeError("storage 질의가 시간 안에 끝나지 않았습니다.") from None
            if line is None:
                code = self._wait_exit()
                # 마지막 ERROR 줄까지 pump가 다 읽게 잠깐 기다린다(프로세스가 끝났으면 stderr도 곧 EOF다).
                self._stderr_thread.join(timeout=1)
                tail = [item.strip() for item in self._stderr if item.strip()][-1:] or ["(stderr 없음)"]
                self.close()
                # psql은 연결 유실(PG 재시작·idle 절단)에 2, SQL 오류(ON_ERROR_STOP)에 3으로 끝난다.
                error = SessionLost if code == 2 else ProbeError
                raise error(f"storage 질의 실패(exit {code}): {tail[0][:300]}")
            if line.rstrip("\r\n") == marker:
                return "".join(out)
            out.append(line)

    def _wait_exit(self) -> int | None:
        try:
            return self._process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            return None

    def close(self) -> None:
        """stdin을 닫으면 psql이 끝나고 `docker exec`도 끝난다. 끝나지 않으면 죽인다."""

        try:
            if self._process.stdin and not self._process.stdin.closed:
                self._process.stdin.close()
        except OSError:
            pass
        if self._process.poll() is None:
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait(timeout=5)


def _psql_literal(value: str) -> str:
    """psql 메타 명령(`\\set`) 인자용 따옴표. 작은따옴표 안에서 psql은 `\\`·`\\'`를 escape로 읽는다."""

    if "\n" in value or "\r" in value:
        raise ProbeError("query variable must be a single line")
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


SessionFactory = Callable[[Sequence[str]], PsqlSession]


class StorageClient:
    """storage 질의는 오래 사는 psql 세션 하나(`PsqlSession`)로 보낸다. 읽기 전용 트랜잭션 안에서만 돈다.

    세션은 (컨테이너·role·port·DB)가 바뀌거나 psql이 끝나면(SQL 오류·PG 재시작·컨테이너 재생성) 다음 질의에서 새로
    띄운다. 감시 루프와 재시작 스레드가 같은 클라이언트를 쓰므로 질의는 잠금으로 한 번에 하나다.
    """

    def __init__(
        self, *, statement_timeout_seconds: int, session_factory: SessionFactory = PsqlSession
    ) -> None:
        self._timeout = int(statement_timeout_seconds)
        self._session_factory = session_factory
        self._session: PsqlSession | None = None
        self._session_lock = threading.Lock()
        self._discovered: tuple[float, str, int] | None = None
        self._lock = threading.Lock()

    def _discover(self, container: str) -> tuple[str, int]:
        with self._lock:
            cached = self._discovered
            now = time.monotonic()
            if cached is not None and now - cached[0] < _DISCOVERY_TTL_SECONDS:
                return cached[1], cached[2]
            try:
                admin = standalone_backup._discover_admin_role(container)
                port = standalone_backup._discover_port(container)
            except standalone_backup.StandaloneBackupError as exc:
                raise ProbeError(f"공용 PostgreSQL 컨테이너를 확인할 수 없습니다: {exc}") from exc
            self._discovered = (now, admin, port)
            return admin, port

    def _argv(self) -> list[str]:
        target = storage_target()
        admin, port = self._discover(target.container)
        return [
            "docker", "exec", "-i", "--user", "postgres",
            "--env", f"PGAPPNAME={_APPLICATION_NAME}",
            target.container,
            "psql", "--username", admin, "--port", str(port), "--dbname", target.database,
            "--no-psqlrc", "--quiet", "--tuples-only", "--no-align",
            "--set", "ON_ERROR_STOP=1",
        ]

    def _live_session(self, argv: list[str]) -> PsqlSession:
        """호출자가 `_session_lock`을 쥔다. 대상이 바뀌었거나 끝난 세션은 버리고 새로 띄운다."""

        session = self._session
        if session is not None and (session.argv != tuple(argv) or not session.alive()):
            session.close()
            session = None
        if session is None:
            try:
                session = self._session_factory(argv)
            except OSError as exc:
                raise ProbeError(f"docker를 실행할 수 없습니다: {exc.strerror or exc}") from exc
            self._session = session
        return session

    def close(self) -> None:
        """세션을 닫는다. 잠금을 기다리지 않는다 — 질의가 도는 중이면 그 질의는 EOF로 측정 실패가 되고 끝난다
        (종료가 statement timeout만큼 붙잡히지 않게)."""

        session, self._session = self._session, None
        if session is not None:
            session.close()

    def query_json(self, sql: str, variables: Mapping[str, str] | None = None) -> Any:
        settings = unset = ""
        for name, value in (variables or {}).items():
            if not re.fullmatch(r"[a-z_]+", name):
                raise ProbeError("invalid query variable name")
            settings += f"\\set {name} {_psql_literal(str(value))}\n"
            # 세션이 이어지므로 변수를 남기지 않는다 — 다음 질의가 이전 값을 몰래 읽지 못하게(marker 앞에서 지운다).
            unset += f"\\unset {name}\n"
        script = (
            settings
            + "BEGIN READ ONLY;\n"
            f"SET LOCAL statement_timeout = '{self._timeout}s';\n"
            "SET LOCAL lock_timeout = '2s';\n"
            f"{sql.strip()}\n"
            "COMMIT;\n"
            + unset
        )
        argv = self._argv()
        with self._session_lock:
            # 살아 있는 세션을 다시 쓸 때만 "쉬던 세션 끊김" 재시도가 의미 있다 — 이미 죽은 세션은 어차피 새로 띄운다.
            reused = self._session is not None and self._session.alive()
            for attempt in (1, 2):
                session = self._live_session(argv)
                try:
                    output = session.run(script, timeout=self._timeout + 15)
                    break
                except SessionLost:
                    self._session = None
                    # 쉬던 세션이 PG 재시작 등으로 끊긴 것은 측정 실패가 아니다 — 새 세션으로 한 번만 다시 한다.
                    if attempt == 2 or not reused:
                        raise
                except ProbeError:
                    self._session = None
                    raise
        # `--quiet`라 BEGIN·SET·COMMIT 태그는 나오지 않는다. 결과는 jsonb 한 값(한 줄)이다.
        text = output.strip()
        if not text:
            raise ProbeError("storage 질의가 결과를 돌려주지 않았습니다.")
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise ProbeError("storage 질의 결과를 해석할 수 없습니다.") from exc

    def instigators(self) -> list[Instigator]:
        rows = self.query_json(_INSTIGATORS_SQL)
        return _rows(rows, instigator_from_row)

    def runs_since(self, since_epoch: float) -> list[RunRecord]:
        rows = self.query_json(_RUNS_SINCE_SQL, {"since": f"{since_epoch:.3f}"})
        return _rows(rows, run_from_row)

    def schedule_runs(
        self, schedules: Sequence[tuple[str, str]], *, limit: int
    ) -> dict[tuple[str, str], list[RunRecord]]:
        """(location, schedule)마다 그 schedule의 job이 같은 location에서 남긴 최근 종료 run."""

        result: dict[tuple[str, str], list[RunRecord]] = {key: [] for key in schedules}
        if not schedules:
            return result
        payload = json.dumps([{"location": loc, "schedule": name} for loc, name in schedules])
        rows = self.query_json(_SCHEDULE_RUNS_SQL, {"schedules": payload, "limit": str(int(limit))})
        for row in _rows(rows, lambda row: row):
            key = (str(row.get("want_location")), str(row.get("want_schedule")))
            record = _rows([row], run_from_row)[0]
            if key in result and record.location == key[0]:
                result[key].append(record)
        return result

    def role_connections(self) -> RoleConnections:
        """storage DB owner role(공용 Dagster role)의 client 연결 수·한도와 instance 전체 자리."""

        result = self.query_json(_ROLE_CONNECTIONS_SQL)
        if not isinstance(result, dict):
            raise ProbeError("role 연결 질의 결과의 모양이 예상과 다릅니다: 객체가 아닙니다")
        if result.get("superuser") is not False:
            # owner가 superuser면(복원·수동 변경) 한도가 걸리지 않고 admin 연결까지 세게 된다 — 판정하지 않는다.
            raise ProbeError("storage DB의 owner role이 superuser이거나 확인되지 않습니다 — 공용 Dagster role이 아닙니다")
        try:
            return role_connections_from_row(result)
        except (KeyError, TypeError, ValueError) as exc:
            raise ProbeError(f"role 연결 질의 결과의 모양이 예상과 다릅니다: {type(exc).__name__}") from exc

    def running_runs(self, location: str) -> int:
        """그 location의 실행 중(STARTING·STARTED·CANCELING) run 수."""

        result = self.query_json(_RUNNING_RUNS_SQL, {"location": location})
        if not isinstance(result, dict) or not isinstance(result.get("running"), int):
            raise ProbeError("실행 중 run 질의 결과의 모양이 예상과 다릅니다.")
        return int(result["running"])

    def tagged_job_runs(
        self, location: str, job: str, tag_key: str, *, since: float, limit: int
    ) -> list[TaggedRun]:
        """(location, job)의 ``since`` 뒤 갱신된 최근 종료 run(최신 먼저)과 각 run의 ``tag_key`` 태그 값."""

        rows = self.query_json(_TAGGED_JOB_RUNS_SQL, {
            "location": location, "job": job, "tag_key": tag_key, "since": f"{since:.3f}",
            "limit": str(int(limit))})

        def convert(row: Mapping[str, Any]) -> TaggedRun:
            tag = row.get("tag_value")
            parent = row.get("retry_of")
            return TaggedRun(record=run_from_row(row), tag=tag if isinstance(tag, str) and tag else None,
                             retry_of=parent if isinstance(parent, str) and parent else None)

        return [item for item in _rows(rows, convert) if item.record.location == location]


def _rows(rows: Any, convert: Callable[[Mapping[str, Any]], Any]) -> list[Any]:
    """질의 결과 행을 바꾼다. 모양이 틀리면 KeyError가 아니라 측정 실패(ProbeError)다."""

    if rows is None:
        return []
    if not isinstance(rows, list):
        raise ProbeError("storage 질의 결과가 목록이 아닙니다.")
    try:
        return [convert(row) for row in rows]
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ProbeError(f"storage 질의 결과의 모양이 예상과 다릅니다: {type(exc).__name__}") from exc


# ---------------------------------------------------------------------------
# 호스트 측정
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DiskObservation:
    path: str
    total_bytes: int
    used_bytes: int
    available_bytes: int

    @property
    def used_percent(self) -> float:
        # df의 Capacity와 같은 식: used / (used + available). root 예약분은 분모에서 빠진다.
        denominator = self.used_bytes + self.available_bytes
        return 0.0 if denominator <= 0 else 100.0 * self.used_bytes / denominator


def read_disk(path: str) -> DiskObservation:
    stat = os.statvfs(path)
    total = stat.f_blocks * stat.f_frsize
    used = (stat.f_blocks - stat.f_bfree) * stat.f_frsize
    available = stat.f_bavail * stat.f_frsize
    return DiskObservation(path=path, total_bytes=total, used_bytes=used, available_bytes=available)


def _docker_text(arguments: list[str], runner: Runner) -> str | None:
    try:
        completed = runner(
            ["docker", *arguments], capture_output=True, text=True, check=False,
            timeout=_DOCKER_TIMEOUT_SECONDS, cwd="/",
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout or ""


def default_disk_paths(runner: Runner = subprocess.run) -> list[str]:
    """`/`, Docker root, 공용 PostgreSQL 데이터 mount. 같은 장치는 하나로 합친다."""

    candidates = ["/"]
    root = (_docker_text(["info", "--format", "{{.DockerRootDir}}"], runner) or "").strip()
    if root:
        candidates.append(root)
    mounts = _docker_text(
        ["inspect", "--format", "{{range .Mounts}}{{.Source}}\t{{.Destination}}\n{{end}}",
         storage_target().container],
        runner,
    )
    for line in (mounts or "").splitlines():
        source, _, destination = line.partition("\t")
        if source and destination.startswith("/var/lib/postgresql"):
            candidates.append(source)
    return candidates


def read_disks(paths: Sequence[str]) -> tuple[list[DiskObservation], list[str]]:
    observations: list[DiskObservation] = []
    errors: list[str] = []
    seen_devices: set[int] = set()
    for path in paths:
        try:
            device = os.stat(path).st_dev
            if device in seen_devices:
                continue
            observation = read_disk(path)
        except OSError as exc:
            errors.append(f"{path}: {exc.strerror or exc}")
            continue
        seen_devices.add(device)
        observations.append(observation)
    return observations, errors


def parse_pressure(text: str) -> dict[str, dict[str, float]]:
    """`/proc/pressure/*` 형식: `some avg10=1.00 avg60=… avg300=… total=…`."""

    result: dict[str, dict[str, float]] = {}
    for line in text.splitlines():
        kind, *pairs = line.split()
        values: dict[str, float] = {}
        for pair in pairs:
            key, _, raw = pair.partition("=")
            try:
                values[key] = float(raw)
            except ValueError:
                continue
        if kind in {"some", "full"}:
            result[kind] = values
    return result


def read_io_pressure(path: str = "/proc/pressure/io") -> dict[str, dict[str, float]] | None:
    """PSI가 꺼진 커널(파일 없음)이면 ``None``."""

    try:
        with open(path, encoding="ascii") as handle:
            return parse_pressure(handle.read())
    except FileNotFoundError:
        return None


@dataclass(frozen=True)
class PrometheusAlerts:
    """중앙 Prometheus의 경보 목록과 재시작 판단 자료(ADR-70).

    Prometheus는 `for`가 `--rules.alert.for-grace-period` 이하인 규칙의 `for` 상태를 재시작 때 되살리지 않는다 — 재시작 직후
    그 경보는 pending(또는 첫 평가 전이면 없음)으로 보인다. 판정 쪽은 ``started_at``부터 ``for_grace_seconds``(+여유) 동안
    "없음"을 해소로 읽지 않는다.
    """

    alerts: list[dict[str, Any]]
    started_at: float
    for_grace_seconds: float


#: Prometheus `model.Duration`(flag 값의 출력 형식, `model.ParseDuration`과 같은 문법): 정수 단위가 y·w·d·h·m·s·ms **순서대로**
#: 각각 많아야 한 번 — `10m`, `1h0m0s`, `1d`, `1w`, `1d2h`(y = 365일, w = 7일). 순서가 어긋나거나 소수·빈 값은 거부한다.
_GO_DURATION = re.compile(r"^(?:(\d+)y)?(?:(\d+)w)?(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?(?:(\d+)ms)?$")
_GO_DURATION_SECONDS = (365 * 86400.0, 7 * 86400.0, 86400.0, 3600.0, 60.0, 1.0, 0.001)
_FRACTION = re.compile(r"(\.\d{6})\d+")


def parse_go_duration(text: str) -> float:
    """Prometheus flag 값(`10m`, `1h0m0s`, `90s`, `1d`, `1w`, `1d2h`)을 초로. 모양이 다르면 ``ValueError``.

    `--rules.alert.for-grace-period`의 기본은 `10m`이지만 운영자가 `1d`로 두면 Prometheus는 `/api/v1/status/flags`에 그대로
    `1d`로 낸다. 그것을 못 읽으면 평가마다 ProbeError가 되어 `prometheus_unreachable`이 거짓으로 울리고 경보 옮기기가 멈춘다.
    값이 유한하지 않으면(자릿수가 터무니없이 긴 값) 거부한다 — 유예 창이 무한이 되어 해소를 영영 판정하지 않게 되지 않도록.
    """

    match = _GO_DURATION.fullmatch(text) if text else None
    if match is None:
        raise ValueError(text)
    seconds = sum(float(number) * unit for number, unit in zip(match.groups(), _GO_DURATION_SECONDS, strict=True)
                  if number is not None)
    if not math.isfinite(seconds):
        raise ValueError(text)
    return seconds


def _prometheus_data(client: Any, base_url: str, path: str) -> Any:
    import httpx

    try:
        response = client.get(base_url + path)
    except httpx.HTTPError as exc:
        raise ProbeError(f"Prometheus에 닿지 못했습니다: {type(exc).__name__}") from exc
    if response.status_code != 200:
        raise ProbeError(f"Prometheus {path}가 HTTP {response.status_code}을 돌려주었습니다")
    try:
        document = response.json()
    except ValueError as exc:
        raise ProbeError(f"Prometheus {path} 응답이 JSON이 아닙니다") from exc
    if not isinstance(document, dict) or document.get("status") != "success":
        raise ProbeError(f"Prometheus {path} 응답 모양이 다릅니다")
    return document.get("data")


def read_prometheus_alerts(base_url: str, timeout_seconds: float, transport: Any = None) -> PrometheusAlerts:
    """중앙 Prometheus의 `/api/v1/alerts`(pending 포함)·기동 시각·for-grace-period.

    닿지 못하거나 응답 모양이 다르면 ``ProbeError``(메시지에 응답 본문을 싣지 않는다 — 경보 문구는 외부 소유다).
    """

    import httpx

    with httpx.Client(timeout=timeout_seconds, transport=transport) as client:
        data = _prometheus_data(client, base_url, "/api/v1/alerts")
        alerts = data.get("alerts") if isinstance(data, dict) else None
        if not isinstance(alerts, list):
            raise ProbeError("Prometheus /api/v1/alerts 응답 모양이 다릅니다")
        runtime = _prometheus_data(client, base_url, "/api/v1/status/runtimeinfo")
        flags = _prometheus_data(client, base_url, "/api/v1/status/flags")
    try:
        started = _FRACTION.sub(r"\1", str(runtime["startTime"])).replace("Z", "+00:00")
        started_at = _dt.datetime.fromisoformat(started).timestamp()
        grace = parse_go_duration(str(flags["rules.alert.for-grace-period"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise ProbeError("Prometheus 기동 시각·for-grace-period를 읽지 못했습니다") from exc
    return PrometheusAlerts([item for item in alerts if isinstance(item, dict)], started_at, grace)


@dataclass(frozen=True)
class ContainerFds:
    """Dagster 컨테이너 하나의 fd 관측. 판정은 **프로세스별 비율**의 최댓값으로 한다.

    n150 fd 고갈(2026-11 감사)은 code-server 안 `dagster api grpc` 프로세스 하나가 soft 한도 1024를 다
    쓴 사건이었다. 컨테이너 합계가 아니라 그 pid의 열린 fd / 그 pid의 soft 한도를 본다.
    """

    container: str
    open_fds: int  # 비율이 가장 큰 프로세스의 열린 fd 수
    nofile_soft_limit: int | None  # 그 프로세스의 soft 한도
    open_fds_total: int
    processes: int
    process_kind: str = "other"  # grpc | code-server | daemon | webserver | other
    pid: int | None = None
    locations: tuple[str, ...] = ()  # 명령줄의 `-m`·`--location-name` 값

    @property
    def ratio(self) -> float | None:
        if not self.nofile_soft_limit:
            return None
        return self.open_fds / self.nofile_soft_limit


def process_kind(args: str) -> str:
    if "dagster api grpc" in args:
        return "grpc"
    if "code-server start" in args:
        return "code-server"
    if "dagster-daemon" in args:
        return "daemon"
    if "dagster-webserver" in args or "dagster_webserver" in args:
        return "webserver"
    return "other"


def location_names(args: str) -> list[str]:
    """명령줄에서 location 이름(`-m <module>`, `--location-name <name>`)을 꺼낸다."""

    tokens = args.split()
    found = []
    for index, token in enumerate(tokens[:-1]):
        value = tokens[index + 1]
        if value.startswith("-"):
            continue
        # `python -m dagster api grpc`의 `-m dagster`는 location이 아니다 — dagster 하위 명령 뒤의 `-m`만 센다.
        if token == "--location-name" or (
                token == "-m" and any(word in {"code-server", "grpc"} for word in tokens[:index])):
            if value not in found:
                found.append(value)
    return found


def _soft_nofile(limits_text: str) -> int | None:
    for line in limits_text.splitlines():
        if line.startswith("Max open files"):
            fields = line[len("Max open files"):].split()
            if fields and fields[0].isdigit():
                return int(fields[0])
            return None
    return None


def dagster_containers(runner: Runner = subprocess.run) -> list[str]:
    output = _docker_text(["ps", "--filter", "name=dagster", "--format", "{{.Names}}"], runner)
    if output is None:
        raise ProbeError("docker ps를 실행할 수 없습니다.")
    return sorted(name.strip() for name in output.splitlines() if name.strip())


def container_processes(container: str, runner: Runner = subprocess.run) -> list[tuple[int, str]]:
    """`docker top`이 주는 **호스트** PID와 명령줄."""

    output = _docker_text(["top", container, "-eo", "pid,args"], runner)
    if output is None:
        return []
    processes: list[tuple[int, str]] = []
    for line in output.splitlines()[1:]:
        pid_text, _, args = line.strip().partition(" ")
        if pid_text.isdigit():
            processes.append((int(pid_text), args.strip()))
    return processes


#: compose probe의 `runs_in_flight`와 같은 표지 — run worker는 multiprocessing spawn 자식이다.
_RUN_WORKER_MARKER = "from multiprocessing.spawn import spawn_main"


def count_run_workers(container: str, runner: Runner = subprocess.run) -> int:
    """컨테이너 안 run worker 프로세스 수. `docker top`을 읽지 못하면 ProbeError(모르면 재시작하지 않는다)."""

    output = _docker_text(["top", container, "-eo", "pid,args"], runner)
    if output is None:
        raise ProbeError(f"{container}의 프로세스를 읽지 못했습니다.")
    return sum(1 for line in output.splitlines()[1:] if _RUN_WORKER_MARKER in line)


def read_container_fds(
    container: str, *, runner: Runner = subprocess.run, proc_root: Path = Path("/proc")
) -> ContainerFds | None:
    """읽을 수 없으면(root가 아님 등) ``None``이다."""

    best: tuple[float, int, int | None, str, int] | None = None
    total = 0
    counted = 0
    locations: list[str] = []
    for pid, args in container_processes(container, runner):
        locations.extend(name for name in location_names(args) if name not in locations)
        try:
            count = len(os.listdir(proc_root / str(pid) / "fd"))
            soft = _soft_nofile((proc_root / str(pid) / "limits").read_text(encoding="ascii"))
        except OSError:
            continue
        counted += 1
        total += count
        # 한도를 모르는 프로세스는 비율 0으로 두되 fd 수로만 비교 대상이 된다.
        score = count / soft if soft else 0.0
        if best is None or (score, count) > (best[0], best[1]):
            best = (score, count, soft, process_kind(args), pid)
    if best is None:
        return None
    return ContainerFds(container=container, open_fds=best[1], nofile_soft_limit=best[2],
                        open_fds_total=total, processes=counted, process_kind=best[3], pid=best[4],
                        locations=tuple(locations))


def read_dagster_fds(
    *, runner: Runner = subprocess.run, proc_root: Path = Path("/proc")
) -> tuple[list[ContainerFds], list[str]]:
    observations: list[ContainerFds] = []
    unreadable: list[str] = []
    for container in dagster_containers(runner):
        observation = read_container_fds(container, runner=runner, proc_root=proc_root)
        if observation is None:
            unreadable.append(container)
        else:
            observations.append(observation)
    return observations, unreadable


# ---------------------------------------------------------------------------
# Map Valkey 상태(`map_valkey_state`) — `docker exec … valkey-cli` 읽기 두 번
# ---------------------------------------------------------------------------

#: registry role. 이 role의 컨테이너를 registry가 이 호스트에 두지 않으면 규칙은 "해당 없음"이다.
MAP_VALKEY_ROLE = "map-valkey"
#: 컨테이너 안 loopback 포트. 정본은 `docker-compose.yml` `kor-travel-map-valkey`의 `--port`(와 `x-map-valkey-url`)다 —
#: `test_plane_watchdog_map_valkey.py`가 둘이 같은지 본다.
MAP_VALKEY_PORT = 12704

#: `ktm:state:v{N}:{dataset}`마다 (prefix, 세대 키 수, orphan 키 수)를 평평한 목록으로 돌려주는 읽기 전용 Lua.
#: orphan = 세대 키(`…:{dataset}:{YYYYMMDDTHHMMSSZ-<8 hex>}:{meta|items|…}`) 가운데 그 dataset의 `current`·`previous` 세대가
#: 아니면서 TTL이 없는(-1) 것 — 영영 만료되지 않는다.
#: **Map의 감사 Lua와 같아야 한다**: kor-travel-map `scripts/n150/valkey-state-audit.sh`(불변식은 Map
#: `docs/architecture/weather-transport-valkey-state.md` D3 6·7). 한쪽을 고치면 다른 쪽도 고친다. valkey 9.0에서 검증했다.
#: SCAN은 스크립트 안에서 keyspace 전체(오늘 n150 약 115키)를 돈다 — 그동안 서버는 다른 명령을 받지 않는다.
VALKEY_STATE_AUDIT_LUA = """\
local out = {}
local seen = {}
local cursor = '0'
repeat
  local page = redis.call('SCAN', cursor, 'MATCH', 'ktm:state:v*', 'COUNT', 500)
  cursor = page[1]
  for _, key in ipairs(page[2]) do
    local prefix, gen = string.match(key, '^(ktm:state:v%d+:[^:]+):(%d%d%d%d%d%d%d%dT%d%d%d%d%d%dZ%-%x%x%x%x%x%x%x%x):%a+$')
    if prefix then
      local entry = seen[prefix]
      if not entry then
        entry = {current = redis.call('GET', prefix .. ':current') or '', previous = redis.call('GET', prefix .. ':previous') or '', keys = 0, orphans = 0}
        seen[prefix] = entry
        table.insert(out, prefix)
      end
      entry.keys = entry.keys + 1
      if gen ~= entry.current and gen ~= entry.previous and redis.call('TTL', key) == -1 then
        entry.orphans = entry.orphans + 1
      end
    end
  end
until cursor == '0'
local reply = {}
for _, prefix in ipairs(out) do
  table.insert(reply, prefix)
  table.insert(reply, seen[prefix].keys)
  table.insert(reply, seen[prefix].orphans)
end
return reply
"""

_STATE_PREFIX = re.compile(r"^ktm:state:v\d+:[^:\s]+$")


@dataclass(frozen=True)
class ValkeyStateDataset:
    prefix: str  # `ktm:state:v{N}:{dataset}`
    keys: int  # 세대 키 수
    orphans: int  # current·previous가 아니고 TTL이 없는 세대 키 수

    @property
    def dataset(self) -> str:
        return self.prefix.split(":", 3)[3]


@dataclass(frozen=True)
class MapValkeyState:
    container: str
    used_memory: int
    maxmemory: int  # 0이면 한도 없음
    maxmemory_policy: str
    datasets: tuple[ValkeyStateDataset, ...]

    @property
    def ratio(self) -> float | None:
        return None if self.maxmemory <= 0 else self.used_memory / self.maxmemory

    @property
    def orphans(self) -> int:
        return sum(item.orphans for item in self.datasets)


def parse_info_memory(text: str) -> tuple[int, int, str]:
    """`INFO memory`(`key:value` 줄, CRLF도 받는다)에서 (used_memory, maxmemory, maxmemory_policy)."""

    fields: dict[str, str] = {}
    for line in text.splitlines():
        key, sep, value = line.strip().partition(":")
        if sep and not key.startswith("#"):
            fields[key] = value.strip()
    try:
        used, limit = int(fields["used_memory"]), int(fields["maxmemory"])
    except (KeyError, ValueError) as exc:
        raise ProbeError("Map Valkey INFO memory 응답에 used_memory·maxmemory가 없습니다") from exc
    if used < 0 or limit < 0:
        raise ProbeError("Map Valkey INFO memory 값이 음수입니다")
    return used, limit, fields.get("maxmemory_policy", "")


def parse_state_audit(text: str) -> list[ValkeyStateDataset]:
    """감사 Lua의 raw 출력(줄마다 prefix·키 수·orphan 수 반복; 빈 결과는 빈 줄 하나)을 읽는다. 모양이 다르면 ProbeError."""

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) % 3:
        raise ProbeError(f"Map Valkey 상태 감사 응답 모양이 다릅니다({len(lines)}줄)")
    datasets: list[ValkeyStateDataset] = []
    for index in range(0, len(lines), 3):
        prefix, keys, orphans = lines[index:index + 3]
        if not _STATE_PREFIX.match(prefix) or not keys.isdigit() or not orphans.isdigit() or int(orphans) > int(keys):
            raise ProbeError("Map Valkey 상태 감사 응답 모양이 다릅니다")
        datasets.append(ValkeyStateDataset(prefix, int(keys), int(orphans)))
    return datasets


def _valkey_cli(container: str, arguments: list[str], timeout_seconds: float, runner: Runner) -> str:
    """컨테이너 안 `valkey-cli`(비밀번호는 컨테이너 env `VALKEYCLI_AUTH` — argv에 두지 않는다). `-e`: 오류 응답이면 0이 아니다."""

    argv = ["docker", "exec", container, "valkey-cli", "-e", "-h", "127.0.0.1", "-p", str(MAP_VALKEY_PORT),
            "--no-auth-warning", *arguments]
    try:
        completed = runner(argv, capture_output=True, text=True, check=False, timeout=timeout_seconds, cwd="/")
    except subprocess.TimeoutExpired as exc:
        raise ProbeError(f"Map Valkey {arguments[0]}가 {timeout_seconds:g}초 안에 끝나지 않았습니다") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise ProbeError(f"docker exec를 실행할 수 없습니다: {type(exc).__name__}") from exc
    if completed.returncode != 0:
        reason = " ".join(((completed.stderr or "") + " " + (completed.stdout or "")).split())[:200]
        raise ProbeError(f"Map Valkey {arguments[0]} 실패(exit {completed.returncode}): {reason or '출력 없음'}")
    return completed.stdout or ""


def read_map_valkey_state(container: str, timeout_seconds: float, runner: Runner = subprocess.run) -> MapValkeyState:
    """`INFO memory`와 감사 Lua(`EVAL_RO`) — 둘 다 읽기만 한다. 어느 하나라도 실패하면 ProbeError."""

    used, limit, policy = parse_info_memory(_valkey_cli(container, ["INFO", "memory"], timeout_seconds, runner))
    datasets = parse_state_audit(_valkey_cli(container, ["EVAL_RO", VALKEY_STATE_AUDIT_LUA, "0"],
                                             timeout_seconds, runner))
    return MapValkeyState(container, used, limit, policy, tuple(datasets))


__all__ = [
    "ContainerFds",
    "DiskObservation",
    "Instigator",
    "MAP_VALKEY_PORT",
    "MAP_VALKEY_ROLE",
    "MapValkeyState",
    "VALKEY_STATE_AUDIT_LUA",
    "ValkeyStateDataset",
    "ProbeError",
    "PrometheusAlerts",
    "PsqlSession",
    "RunRecord",
    "SessionLost",
    "StorageClient",
    "TaggedRun",
    "container_processes",
    "dagster_containers",
    "default_disk_paths",
    "location_names",
    "process_kind",
    "instigator_from_row",
    "parse_pressure",
    "read_dagster_fds",
    "read_disks",
    "read_io_pressure",
    "parse_go_duration",
    "parse_info_memory",
    "parse_state_audit",
    "read_map_valkey_state",
    "read_prometheus_alerts",
    "run_from_row",
    "storage_target",
]
