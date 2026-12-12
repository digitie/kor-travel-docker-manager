"""`ops_monitor` provisioning을 실제 PostgreSQL 18 컨테이너에서 확인한다(ADR-73).

Docker가 없으면 건너뛴다(CI의 ubuntu runner에는 있다). 컨테이너는 시험마다 하나를 띄우고 지운다 — 운영 instance·운영
비밀은 쓰지 않는다. 시험이 보는 것은 설계 §7.1의 경계 그 자체다: 앱 역할은 자기 DB의 활동만 보고, 다른 DB의 세션·문장·
차단 pid는 보지 못하며, `ops_monitor`에 객체를 만들거나 모니터 역할로 바꿀 수 없다. 어긋난 상태는 `verify`가 위반으로
잡고 `provision`이 되돌린다.
"""

from __future__ import annotations

import shutil
import subprocess
import time
import uuid
from collections.abc import Callable, Iterator

import pytest

from kor_travel_docker_manager.services import ops_monitor
from kor_travel_docker_manager.services.ops_console import OpsConsoleApp

IMAGE = "postgres:18-alpine"
ADMIN = "shared_admin"
PASSWORDS = {"app_a": "pw-a-test", "app_b": "pw-b-test", "app_c": "pw-c-test", "app_d": "pw-d-test"}


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        return subprocess.run(["docker", "version"], capture_output=True, timeout=20, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


pytestmark = pytest.mark.skipif(not _docker_available(), reason="Docker daemon not available")


def _admin(container: str, database: str, sql: str) -> str:
    completed = subprocess.run(
        ["docker", "exec", "-i", "--user", "postgres", container, "psql", "-X", "-q", "-tA", "-v", "ON_ERROR_STOP=1",
         "-U", ADMIN, "-d", database, "-f", "-"],
        input=sql, capture_output=True, text=True, timeout=60, check=False,
    )
    assert completed.returncode == 0, completed.stderr
    return completed.stdout


def _as(container: str, role: str, database: str, sql: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", "exec", "-i", "-e", f"PGPASSWORD={PASSWORDS[role]}", container, "psql", "-X", "-q", "-tA",
         "-v", "ON_ERROR_STOP=1", "-h", "127.0.0.1", "-U", role, "-d", database, "-f", "-"],
        input=sql, capture_output=True, text=True, timeout=60, check=False,
    )


def _background(container: str, role: str, database: str, sql: str) -> None:
    command = ["docker", "exec", "-d"]
    if role == ADMIN:
        command += ["--user", "postgres", container, "psql", "-X", "-U", ADMIN, "-d", database, "-c", sql]
    else:
        command += ["-e", f"PGPASSWORD={PASSWORDS[role]}", container, "psql", "-X", "-h", "127.0.0.1", "-U", role,
                    "-d", database, "-c", sql]
    subprocess.run(command, check=True, capture_output=True, timeout=30)


def _wait(predicate: Callable[[], bool], what: str, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.3)
    raise AssertionError(f"timed out waiting for {what}")


@pytest.fixture(scope="module")
def pg18() -> Iterator[str]:
    name = f"ktdm-opsmon-test-{uuid.uuid4().hex[:10]}"
    subprocess.run(
        ["docker", "run", "-d", "--rm", "--network", "none", "--name", name, "-e", f"POSTGRES_USER={ADMIN}",
         "-e", "POSTGRES_PASSWORD=admin-test-only", IMAGE,
         "postgres", "-c", "shared_preload_libraries=pg_stat_statements", "-c", "pg_stat_statements.track=all"],
        check=True, capture_output=True, timeout=300,
    )
    try:
        def ready() -> bool:
            done = subprocess.run(["docker", "exec", name, "pg_isready", "-U", ADMIN, "-h", "127.0.0.1"],
                                  capture_output=True, timeout=20, check=False)
            return done.returncode == 0
        _wait(ready, "postgres ready", timeout=90)
        # 공용 instance의 db-init과 같은 모양: app role이 자기 DB를 소유, PUBLIC CONNECT 회수.
        setup = []
        for suffix in "abcd":
            role = f"app_{suffix}"
            setup.append(f"CREATE ROLE {role} LOGIN PASSWORD '{PASSWORDS[role]}' NOSUPERUSER NOCREATEDB NOCREATEROLE;")
            setup.append(f"CREATE DATABASE db_{suffix} OWNER {role};")
            setup.append(f"REVOKE CONNECT ON DATABASE db_{suffix} FROM PUBLIC;")
            setup.append(f"GRANT CONNECT ON DATABASE db_{suffix} TO {role};")
        _admin(name, "postgres", "\n".join(setup))
        _as(name, "app_a", "db_a", "CREATE TABLE t (id int); INSERT INTO t VALUES (1);")
        # db_c: pg_stat_statements가 이미 public(= DB 소유자 app_c의 스키마, PG15+)에 있다 — 앱이 소유한 스키마.
        _admin(name, "db_c", "CREATE EXTENSION pg_stat_statements WITH SCHEMA public;")
        # db_d: 앱이 먼저 `ops_monitor` 스키마를 만들었다 — Manager는 가져가지 않고 거부해야 한다.
        _as(name, "app_d", "db_d", "CREATE SCHEMA ops_monitor;")
        yield name
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60, check=False)


def _apps(*suffixes: str) -> list[OpsConsoleApp]:
    return [
        OpsConsoleApp(target=f"t{s}", app=f"app-{s}", api_service=None, admin_origin_env="KTDM_PROD_URL_X",
                      database=f"db_{s}", runtime_roles=(f"app_{s}",))
        for s in suffixes
    ]


def _instance(container: str) -> ops_monitor.Instance:
    return ops_monitor.Instance(container=container, admin_role=ADMIN, port="5432")


def _states(results: list[ops_monitor.DatabaseResult]) -> dict[str, str]:
    return {r.database: r.state for r in results}


def _check(result: ops_monitor.DatabaseResult, name: str) -> str:
    return next(c["state"] for c in result.checks if c["check"] == name)


@pytest.fixture(scope="module")
def provisioned(pg18: str) -> str:
    ok, results = ops_monitor.provision(_apps("a", "b", "c"), _instance(pg18))
    assert ok, [r.to_json() for r in results]
    # 멱등: 두 번째도 성공하고 상태가 같다.
    ok, results = ops_monitor.provision(_apps("a", "b", "c"), _instance(pg18))
    assert ok, [r.to_json() for r in results]
    return pg18


def test_verify_is_green_after_provisioning(provisioned: str) -> None:
    ok, results = ops_monitor.verify(_apps("a", "b", "c"), _instance(provisioned))
    assert ok, [r.to_json() for r in results]
    by_db = {r.database: r for r in results}
    assert by_db["db_a"].state == "ok" and by_db["db_b"].state == "ok"
    # db_c: 확장이 앱 소유 스키마에 있어 문장 함수를 만들지 않았다 — 위반이 아니라 unavailable.
    assert by_db["db_c"].state == "unavailable"
    assert _check(by_db["db_c"], "statements") == "unavailable"
    assert _check(by_db["db_a"], "smoke_activity:app_a") == "ok"
    # 문장 함수가 있으면 runtime 역할로 실제로 부른다(확장이 preload되지 않았으면 여기서 빨갛다).
    assert _check(by_db["db_a"], "smoke_statements:app_a") == "ok"
    assert not any(c["check"].startswith("smoke_statements") for c in by_db["db_c"].checks)


def test_app_sees_only_its_own_database_activity(provisioned: str) -> None:
    _background(provisioned, "app_b", "db_b", "SELECT 'marker_b_activity', pg_sleep(30)")
    _wait(lambda: "marker_b_activity" in _admin(provisioned, "postgres",
                                                "SELECT query FROM pg_stat_activity WHERE usename = 'app_b'"),
          "app_b session")
    out = _as(provisioned, "app_a", "db_a",
              "SELECT usename, coalesce(query_excerpt, '') FROM ops_monitor.db_activity();")
    assert out.returncode == 0, out.stderr
    assert "app_a" in out.stdout
    assert "app_b" not in out.stdout and "marker_b_activity" not in out.stdout


def test_same_database_blocking_pair_is_reported(provisioned: str) -> None:
    _background(provisioned, "app_a", "db_a",
                "BEGIN; LOCK TABLE t IN ACCESS EXCLUSIVE MODE; SELECT pg_sleep(30); COMMIT;")
    _wait(lambda: _admin(provisioned, "db_a",
                         "SELECT count(*) FROM pg_locks WHERE mode = 'AccessExclusiveLock' AND granted "
                         "AND relation = 'public.t'::regclass").strip() == "1", "lock holder")
    _background(provisioned, "app_a", "db_a", "SELECT 'marker_waiter', count(*) FROM t;")

    def pair() -> bool:
        out = _as(provisioned, "app_a", "db_a", "SELECT blocked_pid, blocking_pid, relation FROM ops_monitor.db_locks();")
        return out.returncode == 0 and "public.t" in out.stdout
    _wait(pair, "blocked pair in db_locks")
    out = _as(provisioned, "app_a", "db_a",
              "SELECT cardinality(blocked_by), other_db_blocker_count FROM ops_monitor.db_activity() "
              "WHERE query_excerpt LIKE '%marker_waiter%' AND wait_event_type = 'Lock';")
    assert out.stdout.strip() == "1|0", out.stdout


def test_blocker_in_another_database_is_stripped_and_only_counted(provisioned: str) -> None:
    # 공유 catalog(`pg_shdescription`)를 db_b 쪽 세션이 잡으면 db_a 세션이 그것을 기다린다 — 차단 pid는 다른 DB 것이다.
    _background(provisioned, ADMIN, "db_b",
                "BEGIN; LOCK TABLE pg_catalog.pg_shdescription IN ACCESS EXCLUSIVE MODE; SELECT pg_sleep(20); COMMIT;")
    _wait(lambda: _admin(provisioned, "postgres",
                         "SELECT count(*) FROM pg_locks WHERE relation = 'pg_catalog.pg_shdescription'::regclass "
                         "AND granted AND mode = 'AccessExclusiveLock'").strip() == "1", "shared catalog lock")
    _background(provisioned, "app_a", "db_a", "SELECT 'marker_cross_db', count(*) FROM pg_catalog.pg_shdescription;")

    def waiting() -> bool:
        out = _as(provisioned, "app_a", "db_a",
                  "SELECT cardinality(blocked_by), other_db_blocker_count FROM ops_monitor.db_activity() "
                  "WHERE query_excerpt LIKE '%marker_cross_db%' AND wait_event_type = 'Lock';")
        return out.stdout.strip() == "0|1"
    _wait(waiting, "cross-database blocker stripped from blocked_by")
    out = _as(provisioned, "app_a", "db_a", "SELECT count(*) FROM ops_monitor.db_locks() WHERE relation IS NULL;")
    assert out.stdout.strip() == "0"


def test_statements_are_filtered_to_the_current_database(provisioned: str) -> None:
    assert _as(provisioned, "app_b", "db_b", "SELECT 919191 AS marker_stmt_b;").returncode == 0
    assert _as(provisioned, "app_a", "db_a", "SELECT 828282 AS marker_stmt_a;").returncode == 0
    out = _as(provisioned, "app_a", "db_a", "SELECT coalesce(query_normalized, '') FROM ops_monitor.db_statements(500);")
    assert out.returncode == 0, out.stderr
    assert "marker_stmt_a" in out.stdout
    assert "marker_stmt_b" not in out.stdout


@pytest.mark.parametrize("word", ["api_token", "client_secret", "Bearer", "pgp_sym_encrypt", "PASSWORD"])
def test_query_text_with_secret_words_is_withheld(provisioned: str, word: str) -> None:
    # 상수는 pg_stat_statements가 `$n`으로 정규화하므로 낱말을 식별자(열 별칭)로 싣는다.
    marker = f"marker_{uuid.uuid4().hex[:8]}"
    assert _as(provisioned, "app_a", "db_a", f'SELECT 1 AS {marker}, 2 AS "{word}";').returncode == 0
    out = _as(provisioned, "app_a", "db_a",
              f"SELECT count(*) FILTER (WHERE query_normalized LIKE '%{marker}%'), count(*) FROM ops_monitor.db_statements(500);")
    hidden, total = out.stdout.strip().split("|")
    assert hidden == "0" and int(total) > 0, (word, out.stdout)


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE FUNCTION ops_monitor.evil() RETURNS int LANGUAGE sql AS 'SELECT 1';",
        "SET ROLE kt_ops_monitor;",
        "SELECT count(*) FROM ops_monitor_ext.pg_stat_statements;",
        "SELECT count(*) FROM pg_stat_statements;",
        "ALTER FUNCTION ops_monitor.db_activity() SECURITY INVOKER;",
        "DROP FUNCTION ops_monitor.db_activity();",
        "DROP SCHEMA ops_monitor CASCADE;",
    ],
)
def test_the_app_role_cannot_widen_its_access(provisioned: str, sql: str) -> None:
    out = _as(provisioned, "app_a", "db_a", sql)
    assert out.returncode != 0, (sql, out.stdout)


@pytest.mark.parametrize(
    ("tamper", "broken"),
    [
        ("GRANT kt_ops_monitor TO app_a;", "monitor_role_members"),
        ("GRANT CREATE ON SCHEMA ops_monitor TO app_a;", "schema"),
        ("GRANT EXECUTE ON FUNCTION ops_monitor.db_activity() TO PUBLIC;", "functions"),
        ("GRANT USAGE ON SCHEMA ops_monitor_ext TO app_a;", "ext_schema"),
    ],
)
def test_verify_catches_drift_and_provision_repairs_it(provisioned: str, tamper: str, broken: str) -> None:
    _admin(provisioned, "db_a", tamper)
    ok, results = ops_monitor.verify(_apps("a"), _instance(provisioned))
    assert not ok
    assert _check(results[0], broken) == "violation", results[0].to_json()
    ok, results = ops_monitor.provision(_apps("a"), _instance(provisioned))
    assert ok, [r.to_json() for r in results]
    ok, results = ops_monitor.verify(_apps("a"), _instance(provisioned))
    assert ok, [r.to_json() for r in results]


def test_a_schema_the_app_already_owns_is_refused_not_taken_over(pg18: str) -> None:
    ok, results = ops_monitor.provision(_apps("d"), _instance(pg18))
    assert not ok
    assert results[0].state == "error"
    assert "refusing" in (results[0].message or "")
    owner = _admin(pg18, "db_d", "SELECT nspowner::regrole FROM pg_namespace WHERE nspname = 'ops_monitor'")
    assert owner.strip() == "app_d"


def test_a_missing_database_is_reported_not_created(pg18: str) -> None:
    app = OpsConsoleApp(target="tz", app="app-z", api_service=None, admin_origin_env="KTDM_PROD_URL_X",
                        database="db_absent", runtime_roles=("app_a",))
    ok, results = ops_monitor.provision([app], _instance(pg18))
    assert not ok and results[0].state == "absent"
    assert _admin(pg18, "postgres", "SELECT count(*) FROM pg_database WHERE datname = 'db_absent'").strip() == "0"
