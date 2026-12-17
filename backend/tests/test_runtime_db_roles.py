"""앱 runtime LOGIN 역할 one-shot(ADR-74, `docs/runtime-db-roles.md`).

정적 시험은 compose·registry·`.env.example`이 한 사실을 가리키는지 본다: one-shot의 역할·DB·소유 역할 이름 == registry
`ops_console`(runtime_roles 둘째 = runtime 역할, 첫째 = 앱 db-init의 소유 역할), 비밀번호 secret은 one-shot만 받는다,
one-shot은 target 밖(profile 뒤)이라 `ensure`가 돌리지 않는다, Manager가 주는 권한은 CONNECT·확장 스키마 USAGE뿐이다.

실컨테이너 시험(일회용 `postgres:18-alpine`, `--network none`)은 정본 스크립트를 그대로 돌려 common ADR-022 §5.7의 경계가
**권한으로** 성립하는지 본다: runtime 역할은 소유자가 만든 표에 손대지 못하고, `SECURITY DEFINER` 함수 EXECUTE만으로
원장에 쓴다(직접 INSERT는 42501). 단일 역할이면 같은 직접 INSERT가 통과한다는 대조도 둔다.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from test_shared_postgres_runtime_contract import compose_default

from kor_travel_docker_manager.services import ops_console, ops_monitor
from kor_travel_docker_manager.services._common.yaml_strict import (
    load_yaml_rejecting_duplicate_keys,
)
from kor_travel_docker_manager.services.ops_console import OpsConsoleApp

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "docker-compose.yml"
TARGETS = ROOT / "config" / "docker-targets.yml"
ENV_EXAMPLE = ROOT / ".env.example"

#: app → (runtime one-shot, 앱 db-init, db-init의 DB env, db-init의 소유 역할 env, 비밀번호 env)
ONE_SHOTS = {
    "geo": ("kor-travel-shared-db-init-geo-runtime", "kor-travel-shared-db-init-geo", "KOR_TRAVEL_GEO_SHARED_DB",
            "KOR_TRAVEL_GEO_SHARED_APP_USER", "KOR_TRAVEL_GEO_SHARED_RUNTIME_PASSWORD"),
    "concierge": ("kor-travel-shared-db-init-concierge-runtime", "kor-travel-shared-db-init-concierge",
                  "KOR_TRAVEL_CONCIERGE_SHARED_DB", "KOR_TRAVEL_CONCIERGE_SHARED_APP_USER",
                  "KOR_TRAVEL_CONCIERGE_SHARED_RUNTIME_PASSWORD"),
}


def _compose() -> dict[str, Any]:
    document = load_yaml_rejecting_duplicate_keys(COMPOSE.read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def _targets() -> dict[str, Any]:
    document = load_yaml_rejecting_duplicate_keys(TARGETS.read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def _by_app() -> dict[str, OpsConsoleApp]:
    return {item.app: item for item in ops_console.apps(_targets())}


def _script() -> str:
    command = _compose()["x-runtime-role-command"]
    assert command[:2] == ["sh", "-ec"] and len(command) == 3
    return str(command[2])


# ── 정적: 한 사실을 가리키는가 ────────────────────────────────────────────


@pytest.mark.parametrize("app", sorted(ONE_SHOTS))
def test_one_shot_names_match_the_registry_and_the_app_db_init(app: str) -> None:
    services = _compose()["services"]
    one_shot_name, db_init_name, db_env, owner_env, password_env = ONE_SHOTS[app]
    one_shot, db_init = services[one_shot_name], services[db_init_name]
    env = one_shot["environment"]
    item = _by_app()[app]

    # registry: [소유 역할(오늘 DSN 사용자), runtime 역할]. runtime 이름은 literal(재정의 없음)이다.
    assert item.runtime_roles == (compose_default(db_init["environment"][owner_env]), env["RUNTIME_ROLE"])
    assert env["RUNTIME_ROLE"] == f"kor_travel_{app}_runtime"
    assert "${" not in env["RUNTIME_ROLE"]
    assert compose_default(env["OWNER_ROLE"]) == compose_default(db_init["environment"][owner_env])
    assert env["OWNER_ROLE"] == db_init["environment"][owner_env]  # 같은 재정의 변수를 함께 따른다
    assert env["APP_DB"] == db_init["environment"][db_env] and compose_default(env["APP_DB"]) == item.database
    assert env["APP"] == app
    assert env["RUNTIME_ROLE_PASSWORD_ENV"] == password_env
    for key in ("PGHOST", "PGPORT", "PGUSER", "PGDATABASE"):
        assert env[key] == db_init["environment"][key]
    assert one_shot["image"] == db_init["image"]

    # 관리 비밀번호 secret 하나만 받는다. runtime 비밀번호는 stdin이다(최상위 secret이면 모든 호스트 `.env`의 전역 전제가 된다).
    assert one_shot["secrets"] == db_init["secrets"][:1] == [
        {"source": "kor-travel-shared-postgres-password", "target": "/run/secrets/kor-travel-shared-postgres-password"}]
    assert one_shot["command"] == _compose()["x-runtime-role-command"]


@pytest.mark.parametrize("app", sorted(ONE_SHOTS))
def test_one_shot_is_outside_every_target_so_ensure_never_runs_it(app: str) -> None:
    one_shot_name = ONE_SHOTS[app][0]
    one_shot = _compose()["services"][one_shot_name]
    assert one_shot["profiles"] == ["runtime-role"]
    assert one_shot["restart"] == "no"
    assert "depends_on" not in one_shot  # 손으로 `run --rm --no-deps`한다
    assert one_shot_name in _targets()["unowned_services"]


def test_concierge_ops_maintenance_is_separate_from_its_runtime() -> None:
    name = "kor-travel-shared-db-init-concierge-ops-maintenance"
    services = _compose()["services"]
    provision = services[name]
    runtime = services[ONE_SHOTS["concierge"][0]]
    key = "KOR_TRAVEL_CONCIERGE_OPS_MAINTENANCE_PASSWORD"
    assert provision == {
        **runtime,
        "environment": {
            **runtime["environment"],
            "RUNTIME_ROLE": "kor_travel_concierge_ops_maintenance",
            "RUNTIME_ROLE_PASSWORD_ENV": key,
        },
    }
    assert name in _targets()["unowned_services"]
    assert provision["environment"]["RUNTIME_ROLE"] not in _by_app()["concierge"].runtime_roles
    assert f"{key}=" in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()
    assert not re.search(r"\$\{?" + key, COMPOSE.read_text(encoding="utf-8"))
    assert services["kor-travel-concierge-api"]["environment"]["KTC_OPS_PURGE_INTERVAL_SECONDS"] == (
        "${KOR_TRAVEL_CONCIERGE_OPS_PURGE_INTERVAL_SECONDS:-3600}"
    )


def test_the_runtime_passwords_are_not_a_compose_reference_anywhere() -> None:
    # 리뷰(#700 F-1): 최상위 secret은 Manager compose 변경 검사가 문서 전체에서 풀어 보므로(`environment is unresolved`), 그 앱 DB가
    # 없는 호스트에도 키를 요구하게 된다. 그래서 compose는 이 비밀번호를 어떤 형태로도 참조하지 않는다 — stdin으로만 받는다.
    document = _compose()
    assert not any(str(spec.get("environment", "")).endswith("_SHARED_RUNTIME_PASSWORD")
                   for spec in document["secrets"].values())
    text = COMPOSE.read_text(encoding="utf-8")
    assert not re.search(r"\$\{?KOR_TRAVEL_(GEO|CONCIERGE)_SHARED_RUNTIME_PASSWORD", text)


def test_env_example_declares_the_passwords_empty() -> None:
    lines = ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()
    for app in ONE_SHOTS:
        key = ONE_SHOTS[app][4]
        assert f"{key}=" in lines, key


def test_the_script_grants_only_connect_and_extension_usage_and_never_puts_the_password_on_a_command_line() -> None:
    script = _script()
    # Manager가 앱 DB에 주는 권한은 둘뿐이다 — 앱 객체 권한은 앱 migration 몫(ADR-74 결정 3).
    grants = re.findall(r"\bGRANT\b[^;\n]*", script)
    assert sorted(grants) == sorted(['GRANT CONNECT ON DATABASE :"db" TO :"rt"',
                                     'GRANT USAGE ON SCHEMA :"sch" TO :"rt"'])
    # 비밀번호는 psql이 파일에서 읽는다(`\set rp `cat …``) — psql `-v`·`-c` 인자나 env로 넘기지 않는다.
    assert "\\set rp `cat /tmp/runtime-role-password`" in script
    assert 'pw="$$(cat)"' in script and "umask 077" in script
    assert "PASSWORD :'rp'" in script
    assert not re.search(r"-v\s+\w*p\w*=\"?\$\$pw", script)
    assert "PGPASSWORD=\"$$pw" not in script and "PASSWORD '$$" not in script
    # 속성: 로그인만 — superuser·DB/역할 생성·복제·RLS 우회 없음. 구성원 관계는 모두 떼어 낸다.
    assert "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS" in script
    assert "REVOKE %I FROM %I GRANTED BY %I" in script
    # 리뷰(#700 보안 1): ALTER ROLE … PASSWORD 앞에서 pg_stat_statements·로그 경로를 끈다(문장 평문이 PGDATA·로그에 남지 않게).
    before = script.split("ALTER ROLE")[0]
    assert "trap 'rm -f /tmp/runtime-role-password' EXIT" in script
    for line in ("SET LOCAL pg_stat_statements.track_utility = off;", "SET LOCAL log_statement = 'none';", "SET LOCAL log_min_duration_statement = -1;",
                 "SET LOCAL log_lock_waits = off;", "SET LOCAL log_min_error_statement = panic;"):
        assert line in before, line


def test_the_ops_monitor_doc_line_still_names_the_current_dsn_user_first() -> None:
    # `ops-console-prerequisites.md` §3.1 줄은 runtime_roles[0](오늘 DSN 사용자)을 적는다 — runtime 역할은 둘째라 그 줄이 그대로다.
    by_app = _by_app()
    assert by_app["geo"].runtime_roles[0] == "kor_travel_geo_app"
    assert by_app["concierge"].runtime_roles[0] == "kor_travel_concierge_app"


# ── 실컨테이너(PG18) ─────────────────────────────────────────────────────


IMAGE = "postgres:18-alpine"
ADMIN = "shared_admin"
ADMIN_PASSWORD = "admin-test-only-0123456789abcdefghij"
OWNER_PASSWORD = "owner-test-only-0123456789abcdefghij"
FIRST = "a" * 40
SECOND = "rotated-" + "b" * 32


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        return subprocess.run(["docker", "version"], capture_output=True, timeout=20, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


needs_docker = pytest.mark.skipif(not _docker_available(), reason="Docker daemon not available")


def _wait(predicate: Callable[[], bool], what: str, timeout: float = 90.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.3)
    raise AssertionError(f"timed out waiting for {what}")


def _admin(container: str, database: str, sql: str) -> str:
    done = subprocess.run(
        ["docker", "exec", "-i", "--user", "postgres", container, "psql", "-X", "-q", "-tA", "-v", "ON_ERROR_STOP=1",
         "-U", ADMIN, "-d", database, "-f", "-"],
        input=sql, capture_output=True, text=True, timeout=60, check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _login(container: str, role: str, password: str, database: str, sql: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", "exec", "-i", "-e", f"PGPASSWORD={password}", container, "psql", "-X", "-q", "-tA",
         "-v", "ON_ERROR_STOP=1", "-h", "127.0.0.1", "-U", role, "-d", database, "-f", "-"],
        input=sql, capture_output=True, text=True, timeout=60, check=False,
    )


def _write_secret(container: str, path: str, value: str) -> None:
    subprocess.run(["docker", "exec", "-i", container, "sh", "-c", 'mkdir -p /run/secrets && cat > "$1"', "sh", path],
                   input=value, text=True, check=True, capture_output=True, timeout=30)


def _one_shot(container: str, app: str, password: str | None, **override: str) -> subprocess.CompletedProcess[str]:
    """정본 one-shot을 compose가 하듯 돌린다(`$$` → `$`, 기본값 env, secret 파일 두 개). 접속만 시험 instance로."""

    service = _compose()["services"][ONE_SHOTS[app][0]]
    env = {key: compose_default(value) for key, value in service["environment"].items()}
    env.update({"PGHOST": "127.0.0.1", "PGPORT": "5432", "PGUSER": ADMIN, "PGDATABASE": "postgres"}, **override)
    _write_secret(container, "/run/secrets/kor-travel-shared-postgres-password", ADMIN_PASSWORD)
    script = _script().replace("$$", "$")
    exec_env = [item for key, value in env.items() for item in ("-e", f"{key}={value}")]
    # 운영 절차처럼 root `.env` 한 줄 값을 stdin으로(`sed … | docker compose run -T`, 끝 줄바꿈 포함). None = 빈 stdin.
    stdin = "" if password is None else password + "\n"
    done = subprocess.run(["docker", "exec", "-i", *exec_env, container, "sh", "-ec", script],
                          input=stdin, capture_output=True, text=True, timeout=120, check=False)
    subprocess.run(["docker", "exec", container, "rm", "-f", "/tmp/runtime-role-password"], check=True,
                   capture_output=True, timeout=30)
    for secret in (FIRST, SECOND, password or FIRST):
        assert secret not in done.stdout + done.stderr  # 비밀번호가 출력에 새지 않는다
    return done


@pytest.fixture(scope="module")
def pg18() -> Iterator[str]:
    name = f"ktdm-runtime-role-test-{uuid.uuid4().hex[:10]}"
    subprocess.run(
        ["docker", "run", "-d", "--rm", "--network", "none", "--name", name, "-e", f"POSTGRES_USER={ADMIN}",
         "-e", f"POSTGRES_PASSWORD={ADMIN_PASSWORD}", "-e", "POSTGRES_DB=postgres",
         # 공용 instance처럼 TCP는 비밀번호(scram)로만 — 이미지 기본 hba는 127.0.0.1을 trust로 열어 비밀번호 회전을 못 본다.
         "-e", "POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256 --auth-local=trust", IMAGE,
         "postgres", "-c", "shared_preload_libraries=pg_stat_statements", "-c", "pg_stat_statements.track=all",
         "-c", "log_min_duration_statement=0"],
        check=True, capture_output=True, timeout=300,
    )
    try:
        def ready() -> bool:
            done = subprocess.run(["docker", "exec", name, "pg_isready", "-U", ADMIN, "-h", "127.0.0.1"],
                                  capture_output=True, timeout=20, check=False)
            return done.returncode == 0
        _wait(ready, "postgres ready")
        # 앱 db-init과 같은 모양: 소유 역할이 자기 DB를 소유, PUBLIC CONNECT 회수(bootstrap DB 포함), geo는 admin 소유
        # `x_extension`(확장 대신 함수 하나 — postgis 없는 이미지).
        setup = ["REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;"]
        for app in ONE_SHOTS:
            owner, database = f"kor_travel_{app}_app", f"kor_travel_{app}"
            setup += [f"CREATE ROLE {owner} LOGIN PASSWORD '{OWNER_PASSWORD}' NOSUPERUSER NOCREATEDB NOCREATEROLE;",
                      f"CREATE DATABASE {database} OWNER {owner};",
                      f"REVOKE CONNECT ON DATABASE {database} FROM PUBLIC;",
                      f"GRANT CONNECT ON DATABASE {database} TO {owner};"]
        setup.append("CREATE EXTENSION pg_stat_statements;")
        _admin(name, "postgres", "\n".join(setup))
        _admin(name, "kor_travel_geo", "CREATE SCHEMA x_extension; CREATE FUNCTION x_extension.ext_probe() RETURNS int "
                                       "LANGUAGE sql AS 'SELECT 7'; GRANT USAGE ON SCHEMA x_extension TO kor_travel_geo_app;")
        yield name
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60, check=False)


def _role_row(container: str, role: str) -> str:
    return _admin(container, "postgres",
                  "SELECT concat_ws('|', rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls) "
                  f"FROM pg_roles WHERE rolname = '{role}'")


@needs_docker
def test_refusals_change_nothing(pg18: str) -> None:
    # 비밀번호가 없거나(빈 secret 파일 = root .env 빈 값) 짧거나 URL에 못 넣는 문자면 역할을 만들지 않는다.
    for bad in (None, "", "short", "x" * 31, "has space " + "y" * 30, "quote'" + "z" * 30, "x" * 257):
        done = _one_shot(pg18, "concierge", bad)
        assert done.returncode != 0 and "nothing changed" in done.stderr, (bad, done.stderr)
    # 앱 DB가 없거나 소유자가 다르면(앱 db-init 전) 거부한다.
    done = _one_shot(pg18, "concierge", FIRST, APP_DB="kor_travel_missing")
    assert done.returncode != 0 and "run kor-travel-shared-db-init-concierge first" in done.stderr
    done = _one_shot(pg18, "concierge", FIRST, OWNER_ROLE="kor_travel_geo_app")
    assert done.returncode != 0 and "must exist and be owned by kor_travel_geo_app" in done.stderr
    assert _role_row(pg18, "kor_travel_concierge_runtime") == ""


@needs_docker
def test_runtime_role_is_least_privilege_and_the_ledger_rule_is_enforced(pg18: str) -> None:
    done = _one_shot(pg18, "geo", FIRST)
    assert done.returncode == 0, done.stderr
    assert "kor_travel_geo_runtime ready" in done.stdout
    rt, db = "kor_travel_geo_runtime", "kor_travel_geo"
    assert _role_row(pg18, rt) == "t|f|f|f|f|f"
    assert _admin(pg18, "postgres", f"SELECT count(*) FROM pg_auth_members WHERE member = '{rt}'::regrole") == "0"

    # 자기 앱 DB에만 붙는다(bootstrap·다른 앱 DB는 PUBLIC CONNECT가 없다). 확장 스키마 함수는 부른다.
    ok = _login(pg18, rt, FIRST, db, "SELECT current_user, x_extension.ext_probe();")
    assert ok.returncode == 0 and ok.stdout.strip() == f"{rt}|7", ok.stderr
    for other in ("postgres", "kor_travel_concierge"):
        refused = _login(pg18, rt, FIRST, other, "SELECT 1;")
        assert refused.returncode != 0 and "permission denied for database" in refused.stderr, refused.stderr

    # 소유 역할이 만든 원장(common §5.7 모양을 줄인 것): runtime은 SECURITY DEFINER emit_event EXECUTE와 SELECT만 받는다.
    owner = _login(pg18, "kor_travel_geo_app", OWNER_PASSWORD, db, f"""
CREATE SCHEMA ops;
CREATE TABLE ops.ops_event (seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, topic text NOT NULL);
CREATE TABLE ops.domain (id int);
CREATE FUNCTION ops.emit_event(p_topic text) RETURNS void LANGUAGE sql SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp AS 'INSERT INTO ops.ops_event (topic) VALUES (p_topic)';
REVOKE ALL ON TABLE ops.ops_event FROM PUBLIC;
REVOKE ALL ON FUNCTION ops.emit_event(text) FROM PUBLIC;
GRANT USAGE ON SCHEMA ops TO {rt};
GRANT SELECT ON TABLE ops.ops_event TO {rt};
GRANT EXECUTE ON FUNCTION ops.emit_event(text) TO {rt};
""")
    assert owner.returncode == 0, owner.stderr
    emitted = _login(pg18, rt, FIRST, db, "SELECT ops.emit_event('t'); SELECT count(*) FROM ops.ops_event;")
    assert emitted.returncode == 0 and emitted.stdout.strip().splitlines()[-1] == "1", emitted.stderr
    for bypass in ("INSERT INTO ops.ops_event (topic) VALUES ('bypass');",       # 원장 직접 쓰기
                   "DELETE FROM ops.ops_event;",
                   "SELECT * FROM ops.domain;",                                  # 앱 migration이 GRANT하지 않은 표
                   "CREATE TABLE public.mine (id int);",                         # PG15+ public CREATE 없음
                   "CREATE SCHEMA mine;",
                   "SET ROLE kor_travel_geo_app;",                               # 소유 역할로 바꾸기
                   "CREATE OR REPLACE FUNCTION ops.emit_event(p_topic text) RETURNS void LANGUAGE sql AS 'SELECT';"):
        refused = _login(pg18, rt, FIRST, db, bypass)
        assert refused.returncode != 0 and ("permission denied" in refused.stderr or "must be owner" in refused.stderr), \
            (bypass, refused.stderr)
    # 대조: 역할이 하나면(오늘 모양) 같은 직접 쓰기가 통과한다 — GRANT는 소유자에게 아무것도 막지 못한다.
    single = _login(pg18, "kor_travel_geo_app", OWNER_PASSWORD, db, "INSERT INTO ops.ops_event (topic) VALUES ('bypass');")
    assert single.returncode == 0, single.stderr


@needs_docker
def test_rerun_rotates_the_password_and_strips_memberships(pg18: str) -> None:
    rt, db = "kor_travel_concierge_runtime", "kor_travel_concierge"
    assert _one_shot(pg18, "concierge", FIRST).returncode == 0
    # 드리프트: 누군가 소유 역할을 runtime에 붙였다(SET ROLE로 소유자가 된다) + 속성을 넓혔다.
    _admin(pg18, "postgres", f"GRANT kor_travel_concierge_app TO {rt} WITH SET TRUE; ALTER ROLE {rt} CREATEDB;")
    assert _login(pg18, rt, FIRST, db, "SET ROLE kor_travel_concierge_app;").returncode == 0

    done = _one_shot(pg18, "concierge", SECOND)
    assert done.returncode == 0, done.stderr
    assert _admin(pg18, "postgres", f"SELECT count(*) FROM pg_auth_members WHERE member = '{rt}'::regrole") == "0"
    assert _role_row(pg18, rt) == "t|f|f|f|f|f"
    assert _login(pg18, rt, FIRST, db, "SELECT 1;").returncode != 0           # 옛 비밀번호는 끝났다
    assert _login(pg18, rt, SECOND, db, "SELECT 1;").returncode == 0
    assert _login(pg18, rt, SECOND, db, "SET ROLE kor_travel_concierge_app;").returncode != 0
    # 두 번째 실행도 같은 상태(멱등).
    assert _one_shot(pg18, "concierge", SECOND).returncode == 0
    assert _login(pg18, rt, SECOND, db, "SELECT 1;").returncode == 0


@needs_docker
def test_a_role_that_owns_something_is_refused(pg18: str) -> None:
    rt, db = "kor_travel_concierge_runtime", "kor_travel_concierge"
    assert _one_shot(pg18, "concierge", SECOND).returncode == 0
    _admin(pg18, db, f"CREATE TABLE owned_by_runtime (id int); ALTER TABLE owned_by_runtime OWNER TO {rt};")
    try:
        done = _one_shot(pg18, "concierge", FIRST)
        assert done.returncode != 0 and f"{rt} owns 1 object(s)" in done.stderr, done.stderr
        assert _login(pg18, rt, SECOND, db, "SELECT 1;").returncode == 0     # 비밀번호도 그대로다
    finally:
        _admin(pg18, db, "DROP TABLE owned_by_runtime;")


@needs_docker
def test_runtime_role_with_members_is_refused_before_password_rotation(pg18: str) -> None:
    rt, db = "kor_travel_geo_runtime", "kor_travel_geo"
    assert _one_shot(pg18, "geo", FIRST).returncode == 0
    _admin(pg18, db, f"GRANT {rt} TO kor_travel_concierge_app;")
    try:
        done = _one_shot(pg18, "geo", SECOND)
        assert done.returncode != 0 and "role membership grant(s)" in done.stderr, done.stderr
        assert _login(pg18, rt, FIRST, db, "SELECT 1;").returncode == 0
        assert _login(pg18, rt, SECOND, db, "SELECT 1;").returncode != 0
    finally:
        _admin(pg18, db, f"REVOKE {rt} FROM kor_travel_concierge_app;")


@needs_docker
def test_unavailable_extension_schema_rolls_back_password_rotation(pg18: str) -> None:
    rt, db = "kor_travel_geo_runtime", "kor_travel_geo"
    assert _one_shot(pg18, "geo", FIRST).returncode == 0
    done = _one_shot(pg18, "geo", SECOND, EXTENSION_SCHEMA="does_not_exist")
    assert done.returncode != 0 and "does_not_exist" in done.stderr, done.stderr
    assert _login(pg18, rt, FIRST, db, "SELECT 1;").returncode == 0
    assert _login(pg18, rt, SECOND, db, "SELECT 1;").returncode != 0


@needs_docker
def test_ops_monitor_provisions_and_verifies_both_registry_roles(pg18: str) -> None:
    # registry `ops_console.runtime_roles` = [소유 역할, runtime 역할] 그대로 provision·verify가 초록이다.
    assert _one_shot(pg18, "geo", FIRST).returncode == 0
    item = _by_app()["geo"]
    instance = ops_monitor.Instance(container=pg18, admin_role=ADMIN, port="5432")
    ok, results = ops_monitor.provision([item], instance)
    assert ok, results
    ok, results = ops_monitor.verify([item], instance)
    assert ok, results
    called = _login(pg18, "kor_travel_geo_runtime", FIRST, item.database, "SELECT ops_monitor.contract_version();")
    assert called.returncode == 0 and called.stdout.strip() == str(ops_monitor.CONTRACT_VERSION), called.stderr


@needs_docker
def test_the_password_does_not_land_in_pg_stat_statements_or_the_server_log(pg18: str) -> None:
    # 공용 instance처럼 track=all + 모든 문장 로그(`log_min_duration_statement=0`) — 그래도 ALTER ROLE의 평문이 남지 않는다.
    marker = "leakcheck" + "c" * 30
    assert _one_shot(pg18, "concierge", marker).returncode == 0
    texts = _admin(pg18, "postgres", "SELECT coalesce(string_agg(query, ' '), '') FROM pg_stat_statements")
    assert marker not in texts
    logs = subprocess.run(["docker", "logs", pg18], capture_output=True, text=True, timeout=60, check=False)
    assert marker not in logs.stdout + logs.stderr
    assert _login(pg18, "kor_travel_concierge_runtime", marker, "kor_travel_concierge", "SELECT 1;").returncode == 0


@needs_docker
def test_other_connectable_databases_are_reported(pg18: str) -> None:
    _admin(pg18, "postgres", "CREATE DATABASE open_to_public;")  # PUBLIC CONNECT 기본값(n150 pinvi와 같은 모양)
    try:
        done = _one_shot(pg18, "geo", FIRST)
        assert done.returncode == 0, done.stderr
        assert "can also CONNECT to: open_to_public" in done.stderr
    finally:
        _admin(pg18, "postgres", "DROP DATABASE open_to_public;")
