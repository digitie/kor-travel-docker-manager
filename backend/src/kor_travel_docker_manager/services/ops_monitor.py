"""앱 DB마다 `ops_monitor` — 공용 PostgreSQL에서 자기 DB 활동만 보는 `SECURITY DEFINER` 함수(ADR-73).

## 왜 이 모듈이 필요한가

공용 운영 콘솔(kor-travel-common ops-console §7.1)의 자원·정체 화면은 앱 DB의 긴 transaction·lock 대기·느린 문장을 본다.
공유 instance에서 앱 역할에 `pg_read_all_stats`를 주면 **다른 앱 DB의 세션·쿼리 원문까지 보인다** — `datname` 거름은 앱
코드일 뿐 경계가 아니다. 그래서 DB 관리자(Manager)가 DB마다 함수를 만들고, 경계는 함수 정의 안에 둔다.

## 모양(불변 조건 — `verify`가 하나씩 본다)

- **모니터 역할 `kt_ops_monitor`**(cluster 전역, 하나): `NOLOGIN`·비superuser·`CONNECTION LIMIT 0`, `pg_read_all_stats`의
  INHERIT 구성원. **구성원이 0명이다** — 앱 역할(migration 역할 포함)이 구성원이면 `INHERIT FALSE`여도 `SET ROLE`로
  `pg_read_all_stats`를 얻는다(Map처럼 API 컨테이너가 alembic을 돌리면 그 자격이 runtime에 있다). 앱 역할 목록에 기대지
  않고 "구성원 0"으로 두면 누가 새로 붙어도 잡힌다. `provision`은 붙은 구성원을 떼어 낸다.
- **스키마 `ops_monitor`**: 모니터 역할 소유. PUBLIC 권한 없음, 앱 runtime 역할에 `USAGE`만(앱은 `CREATE`가 없다).
  다른 소유자의 `ops_monitor`가 이미 있거나 안에 남의 객체가 있으면 **고치지 않고 거부한다**(앱이 먼저 만든 이름일 수 있다).
- **함수**(모두 모니터 역할 소유·`SECURITY DEFINER`·`SET search_path = pg_catalog, pg_temp`·객체 스키마 한정, PUBLIC
  EXECUTE 없음, 앱 runtime 역할에 EXECUTE만):
  `contract_version()`, `db_activity()`(현재 DB의 `pg_stat_activity`, `pg_blocking_pids`에서 다른 DB pid를 지우고 그 수만
  센다), `db_locks()`(현재 DB 안의 대기→차단 쌍), `db_statements(p_limit)`(`pg_stat_statements`를 `dbid` = 현재 DB로 거름).
  쿼리 텍스트는 superuser 세션이거나 비밀을 실을 만한 낱말(`SECRET_TEXT_PATTERN` — password·secret·token·api key·
  credential·bearer·authorization·pgcrypto 함수 등)이 든 문장이면 `NULL`이고, 활동은 300자, 문장은 정규화 문 1000자로 자른다.
- **`pg_stat_statements`는 앱이 소유하지 않는 스키마에 있어야 한다.** 스키마 소유자는 그 안의 남의 함수도 지울 수 있다 —
  앱이 확장 함수를 지우고 같은 이름으로 자기 함수를 두면 `SECURITY DEFINER`가 그것을 모니터 권한으로 부른다. 확장이 없으면
  superuser 소유 `ops_monitor_ext`(앱 USAGE 없음)에 만든다. 이미 superuser가 아닌 소유자의 스키마(PG15+ `public`은 DB 소유자
  = 앱)에 있으면 옮기지 않고(앱 참조가 깨질 수 있다) `db_statements`를 만들지 않으며 `verify`가 `unavailable`로 보고한다.

## 실행 경로

`postgres_hba_posture`와 같다 — 이 호스트의 공용 PostgreSQL 컨테이너에 `docker exec --user postgres … psql`로 컨테이너 안
unix socket(`local … trust`)에 admin으로 붙는다. **비밀번호를 읽지 않는다.** SQL은 stdin으로 넣고(argv·프로세스 목록에
남지 않는다), DB 하나는 transaction 하나다(`--single-transaction`, `ON_ERROR_STOP`). 값은 식별자 regex를 통과한 것만 따옴표로
싣는다.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal

from kor_travel_docker_manager.services import ops_console, registry
from kor_travel_docker_manager.services.postgres_hba_posture import (
    _CONTAINER_NAME,
    _ROLE_NAME,
    _discover_port,
    _env_map,
    _inspect,
    _live_runs_postgres_server,
)

MONITOR_ROLE: Final = "kt_ops_monitor"
SCHEMA: Final = "ops_monitor"
EXT_SCHEMA: Final = "ops_monitor_ext"
CONTRACT_VERSION: Final = 1
#: 함수 이름 → 인자 서명. verify는 정확히 이 집합(그 밖의 함수·관계가 있으면 위반)을 본다.
FUNCTIONS: Final = {
    "contract_version": "",
    "db_activity": "",
    "db_locks": "",
    "db_statements": "integer",
}
#: 이 호스트의 공용 PostgreSQL(registry 컨테이너 id).
SHARED_POSTGRES_CONTAINER: Final = "kor-travel-shared-postgresql"
SEARCH_PATH: Final = "search_path=pg_catalog, pg_temp"
#: 이 낱말이 든 쿼리 텍스트는 돌려주지 않는다(대소문자 무시 POSIX regex). 앱 쪽 가림(common §10)이 한 번 더 걸지만, 공용
#: instance에서 원문이 함수 밖으로 나가는 것 자체를 줄인다. 작은따옴표·`$`·`%`는 넣지 않는다(SQL·format 문자열 안에 들어간다).
SECRET_TEXT_PATTERN: Final = (
    r"passw|secret|token|api_?key|private_?key|credential|bearer|authoriz|pgp_|encrypt|decrypt|crypt\(|hmac|digest\("
)

_PSQL_TIMEOUT_SECONDS: Final = 60.0
_FIELD_SEPARATOR: Final = "|"


class OpsMonitorError(RuntimeError):
    pass


def _ident(name: str) -> str:
    """SQL 식별자 — regex를 통과한 이름만 따옴표로 감싼다."""

    if ops_console.SQL_IDENTIFIER.fullmatch(name) is None:
        raise OpsMonitorError(f"not a plain lowercase SQL identifier: {name!r}")
    return f'"{name}"'


def _literal(name: str) -> str:
    _ident(name)
    return f"'{name}'"


# ── SQL ──────────────────────────────────────────────────────────────────


def role_sql() -> str:
    """cluster 전역 모니터 역할(bootstrap DB에서 한 번). 멱등."""

    role = _ident(MONITOR_ROLE)
    literal = _literal(MONITOR_ROLE)
    return f"""
SET LOCAL lock_timeout = '5s';
DO $ktdm$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = {literal}) THEN
    CREATE ROLE {role} NOLOGIN;
  END IF;
END
$ktdm$;
ALTER ROLE {role} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS INHERIT
  CONNECTION LIMIT 0 PASSWORD NULL;
GRANT pg_read_all_stats TO {role} WITH INHERIT TRUE;
-- 구성원 0(불변 조건): 붙은 구성원을 떼고, 모니터 역할이 pg_read_all_stats 밖의 역할을 물려받지 않게 한다.
DO $ktdm$
DECLARE r record;
BEGIN
  FOR r IN
    SELECT m.member::regrole::text AS member, m.grantor::regrole::text AS grantor
    FROM pg_catalog.pg_auth_members m WHERE m.roleid = {literal}::regrole
  LOOP
    EXECUTE pg_catalog.format('REVOKE %s FROM %s GRANTED BY %s CASCADE', {literal}::regrole, r.member, r.grantor);
    RAISE NOTICE 'ktdm-ops-monitor: removed member % of %', r.member, {literal};
  END LOOP;
  FOR r IN
    SELECT m.roleid::regrole::text AS parent, m.grantor::regrole::text AS grantor
    FROM pg_catalog.pg_auth_members m
    WHERE m.member = {literal}::regrole AND m.roleid <> 'pg_read_all_stats'::regrole
  LOOP
    EXECUTE pg_catalog.format('REVOKE %s FROM %s GRANTED BY %s CASCADE', r.parent, {literal}::regrole, r.grantor);
    RAISE NOTICE 'ktdm-ops-monitor: removed % from %', r.parent, {literal};
  END LOOP;
END
$ktdm$;
"""


def _array(roles: Sequence[str]) -> str:
    return "ARRAY[" + ", ".join(_literal(role) for role in roles) + "]::text[]"


def _schema_acl(schema: str, keep: Sequence[str]) -> str:
    """스키마 ACL을 소유자 + `keep` 역할의 USAGE만 남게 맞춘다(PUBLIC·그 밖의 grantee는 회수 — CREATE 포함)."""

    return f"""
DO $ktdm$
DECLARE g record; want text;
BEGIN
  EXECUTE pg_catalog.format('REVOKE ALL ON SCHEMA %I FROM PUBLIC', {_literal(schema)});
  FOR g IN
    SELECT DISTINCT a.grantee::regrole::text AS grantee
    FROM pg_catalog.pg_namespace n, LATERAL pg_catalog.aclexplode(n.nspacl) AS a
    WHERE n.nspname = {_literal(schema)} AND a.grantee <> 0 AND a.grantee <> n.nspowner
  LOOP
    EXECUTE pg_catalog.format('REVOKE ALL ON SCHEMA %I FROM %s', {_literal(schema)}, g.grantee);
  END LOOP;
  FOREACH want IN ARRAY {_array(keep)} LOOP
    EXECUTE pg_catalog.format('GRANT USAGE ON SCHEMA %I TO %I', {_literal(schema)}, want);
  END LOOP;
END
$ktdm$;
"""


def _functions_acl(keep: Sequence[str]) -> str:
    """`ops_monitor`의 모든 함수: PUBLIC·그 밖의 grantee 회수, `keep` 역할에 EXECUTE만."""

    return f"""
DO $ktdm$
DECLARE f record; g record; want text;
BEGIN
  FOR f IN
    SELECT p.oid::regprocedure::text AS sig, p.proacl, p.proowner
    FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = {_literal(SCHEMA)}
  LOOP
    EXECUTE pg_catalog.format('REVOKE ALL ON FUNCTION %s FROM PUBLIC', f.sig);
    FOR g IN
      SELECT DISTINCT a.grantee::regrole::text AS grantee FROM pg_catalog.aclexplode(f.proacl) AS a
      WHERE a.grantee <> 0 AND a.grantee <> f.proowner
    LOOP
      EXECUTE pg_catalog.format('REVOKE ALL ON FUNCTION %s FROM %s', f.sig, g.grantee);
    END LOOP;
    FOREACH want IN ARRAY {_array(keep)} LOOP
      EXECUTE pg_catalog.format('GRANT EXECUTE ON FUNCTION %s TO %I', f.sig, want);
    END LOOP;
  END LOOP;
END
$ktdm$;
"""


def provision_sql(database: str, runtime_roles: Sequence[str]) -> str:
    """앱 DB 하나(그 DB에 붙어서 실행). 멱등 — 두 번 돌려도 같은 상태이고, 어긋난 ACL·구성원은 되돌린다."""

    _ident(database)
    if not runtime_roles:
        raise OpsMonitorError("at least one runtime role is required")
    role_literals = ", ".join(_literal(role) for role in runtime_roles)
    monitor = _ident(MONITOR_ROLE)
    monitor_literal = _literal(MONITOR_ROLE)
    schema = _ident(SCHEMA)
    ext = _ident(EXT_SCHEMA)
    schema_literal = _literal(SCHEMA)
    ext_literal = _literal(EXT_SCHEMA)
    return f"""
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = pg_catalog, pg_temp;
DO $ktdm$
DECLARE owner_name text; missing text;
BEGIN
  IF pg_catalog.current_database() <> {_literal(database)} THEN
    RAISE EXCEPTION 'ktdm-ops-monitor: connected to % but asked for {database}', pg_catalog.current_database();
  END IF;
  SELECT pg_catalog.string_agg(want, ', ') INTO missing
  FROM pg_catalog.unnest(ARRAY[{role_literals}]::text[]) AS want
  WHERE NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname = want);
  IF missing IS NOT NULL THEN
    RAISE EXCEPTION 'ktdm-ops-monitor: runtime role(s) % do not exist on this instance', missing;
  END IF;
  SELECT n.nspowner::regrole::text INTO owner_name FROM pg_catalog.pg_namespace n WHERE n.nspname = {schema_literal};
  IF owner_name IS NOT NULL AND owner_name <> {monitor_literal} THEN
    RAISE EXCEPTION 'ktdm-ops-monitor: schema {SCHEMA} already exists owned by % — refusing to take it over', owner_name;
  END IF;
  IF EXISTS (SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = {schema_literal})
     OR EXISTS (SELECT 1 FROM pg_catalog.pg_type t JOIN pg_catalog.pg_namespace n ON n.oid = t.typnamespace
                WHERE n.nspname = {schema_literal} AND t.typrelid = 0 AND t.typelem = 0)
     OR EXISTS (SELECT 1 FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
                WHERE n.nspname = {schema_literal} AND p.proowner <> {monitor_literal}::regrole) THEN
    RAISE EXCEPTION 'ktdm-ops-monitor: schema {SCHEMA} holds objects Manager did not create — refusing';
  END IF;
  SELECT n.nspowner::regrole::text INTO owner_name FROM pg_catalog.pg_namespace n
  WHERE n.nspname = {ext_literal} AND NOT (SELECT r.rolsuper FROM pg_catalog.pg_roles r WHERE r.oid = n.nspowner);
  IF owner_name IS NOT NULL THEN
    RAISE EXCEPTION 'ktdm-ops-monitor: schema {EXT_SCHEMA} is owned by non-superuser % — refusing', owner_name;
  END IF;
END
$ktdm$;

CREATE SCHEMA IF NOT EXISTS {schema} AUTHORIZATION {monitor};
{_schema_acl(SCHEMA, runtime_roles)}
COMMENT ON SCHEMA {schema} IS 'kor-travel-docker-manager ops_monitor v{CONTRACT_VERSION} (ADR-73) — managed; do not modify';

CREATE SCHEMA IF NOT EXISTS {ext};
{_schema_acl(EXT_SCHEMA, [MONITOR_ROLE])}
CREATE EXTENSION IF NOT EXISTS pg_stat_statements WITH SCHEMA {ext};

SET LOCAL ROLE {monitor};

CREATE OR REPLACE FUNCTION {schema}.contract_version()
RETURNS integer
LANGUAGE sql IMMUTABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $f$ SELECT {CONTRACT_VERSION} $f$;

CREATE OR REPLACE FUNCTION {schema}.db_activity()
RETURNS TABLE (
  pid integer, usename text, application_name text, backend_type text, state text,
  wait_event_type text, wait_event text, backend_start timestamptz, xact_start timestamptz,
  query_start timestamptz, state_change timestamptz, backend_xid_age integer, backend_xmin_age integer,
  query_id bigint, query_excerpt text, blocked_by integer[], other_db_blocker_count integer)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $f$
  WITH here AS (
    SELECT d.oid FROM pg_catalog.pg_database d WHERE d.datname = pg_catalog.current_database()
  ), act AS (
    SELECT a.* FROM pg_catalog.pg_stat_activity a JOIN here ON a.datid = here.oid
  ), blocking AS (
    SELECT a.pid, pg_catalog.pg_blocking_pids(a.pid) AS pids FROM act a
  )
  SELECT a.pid, a.usename::text, a.application_name, a.backend_type, a.state,
         a.wait_event_type, a.wait_event, a.backend_start, a.xact_start,
         a.query_start, a.state_change, pg_catalog.age(a.backend_xid), pg_catalog.age(a.backend_xmin),
         a.query_id,
         CASE WHEN r.rolsuper IS DISTINCT FROM false OR a.query OPERATOR(pg_catalog.~*) '{SECRET_TEXT_PATTERN}' THEN NULL
              ELSE pg_catalog.left(a.query, 300) END,
         ARRAY(SELECT x FROM pg_catalog.unnest(b.pids) AS x WHERE x IN (SELECT pid FROM act) ORDER BY x),
         (SELECT pg_catalog.count(*) FROM pg_catalog.unnest(b.pids) AS x WHERE x NOT IN (SELECT pid FROM act))::integer
  FROM act a
  JOIN blocking b ON b.pid = a.pid
  LEFT JOIN pg_catalog.pg_roles r ON r.oid = a.usesysid
$f$;

CREATE OR REPLACE FUNCTION {schema}.db_locks()
RETURNS TABLE (
  blocked_pid integer, blocking_pid integer, locktype text, mode text, relation text, wait_start timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $f$
  WITH here AS (
    SELECT d.oid FROM pg_catalog.pg_database d WHERE d.datname = pg_catalog.current_database()
  ), act AS (
    SELECT a.pid FROM pg_catalog.pg_stat_activity a JOIN here ON a.datid = here.oid
  ), waiting AS (
    SELECT l.pid, l.locktype, l.mode, l.waitstart,
           CASE WHEN l.relation IS NOT NULL AND l.database = (SELECT oid FROM here)
                THEN l.relation::pg_catalog.regclass::text END AS relation
    FROM pg_catalog.pg_locks l
    WHERE NOT l.granted AND l.pid IN (SELECT pid FROM act)
  )
  SELECT w.pid, b.blocker, w.locktype, w.mode, w.relation, w.waitstart
  FROM waiting w
  CROSS JOIN LATERAL pg_catalog.unnest(pg_catalog.pg_blocking_pids(w.pid)) AS b(blocker)
  WHERE b.blocker IN (SELECT pid FROM act)
  ORDER BY w.pid, b.blocker
$f$;

RESET ROLE;
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = pg_catalog, pg_temp;

-- db_statements: pg_stat_statements가 앱이 소유하지 않는(superuser 소유) 스키마에 있을 때만 만든다.
DO $ktdm$
DECLARE ext_schema text; safe boolean;
BEGIN
  SELECT n.nspname, r.rolsuper INTO ext_schema, safe
  FROM pg_catalog.pg_extension e
  JOIN pg_catalog.pg_namespace n ON n.oid = e.extnamespace
  JOIN pg_catalog.pg_roles r ON r.oid = n.nspowner
  WHERE e.extname = 'pg_stat_statements';
  IF ext_schema IS NULL OR NOT safe THEN
    EXECUTE 'DROP FUNCTION IF EXISTS {SCHEMA}.db_statements(integer)';
    RAISE NOTICE 'ktdm-ops-monitor: db_statements unavailable (pg_stat_statements in schema %, superuser-owned=%)',
      ext_schema, safe;
    RETURN;
  END IF;
  IF ext_schema <> {ext_literal} THEN
    EXECUTE pg_catalog.format('GRANT USAGE ON SCHEMA %I TO {MONITOR_ROLE}', ext_schema);
  END IF;
  EXECUTE 'SET LOCAL ROLE {MONITOR_ROLE}';
  EXECUTE pg_catalog.format($sql$
    CREATE OR REPLACE FUNCTION {SCHEMA}.db_statements(p_limit integer DEFAULT 50)
    RETURNS TABLE (
      query_id bigint, toplevel boolean, calls bigint, total_exec_time_ms double precision,
      mean_exec_time_ms double precision, max_exec_time_ms double precision, rows bigint,
      shared_blks_hit bigint, shared_blks_read bigint, temp_blks_written bigint, query_normalized text)
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp
    AS $body$
      SELECT s.queryid, s.toplevel, s.calls, s.total_exec_time, s.mean_exec_time, s.max_exec_time, s.rows,
             s.shared_blks_hit, s.shared_blks_read, s.temp_blks_written,
             CASE WHEN r.rolsuper IS DISTINCT FROM false OR s.query OPERATOR(pg_catalog.~*) '{SECRET_TEXT_PATTERN}' THEN NULL
                  ELSE pg_catalog.left(s.query, 1000) END
      FROM %I.pg_stat_statements(true) AS s
      LEFT JOIN pg_catalog.pg_roles r ON r.oid = s.userid
      WHERE s.dbid = (SELECT d.oid FROM pg_catalog.pg_database d WHERE d.datname = pg_catalog.current_database())
      ORDER BY s.total_exec_time DESC
      LIMIT LEAST(GREATEST(COALESCE(p_limit, 50), 1), 500)
    $body$
  $sql$, ext_schema);
  EXECUTE 'RESET ROLE';
END
$ktdm$;

{_functions_acl(runtime_roles)}
"""


def verify_sql(database: str, runtime_roles: Sequence[str]) -> str:
    """앱 DB 하나의 불변 조건 — `check|state|detail` 행들. state는 `ok`·`violation`·`unavailable`."""

    _ident(database)
    role_array = "ARRAY[" + ", ".join(_literal(role) for role in runtime_roles) + "]::text[]"
    monitor = _literal(MONITOR_ROLE)
    schema = _literal(SCHEMA)
    ext = _literal(EXT_SCHEMA)
    expected_functions = "ARRAY[" + ", ".join(
        _literal_signature(f"{SCHEMA}.{name}({args})") for name, args in FUNCTIONS.items()
    ) + "]::text[]"
    return f"""
SET search_path = pg_catalog, pg_temp;
WITH
mon AS (SELECT r.* FROM pg_catalog.pg_roles r WHERE r.rolname = {monitor}),
runtime AS (SELECT u.name, r.oid, r.rolsuper FROM pg_catalog.unnest({role_array}) AS u(name)
            LEFT JOIN pg_catalog.pg_roles r ON r.rolname = u.name),
fn AS (
  SELECT p.oid, p.oid::regprocedure::text AS signature, p.proowner, p.prosecdef, p.proconfig, p.proacl
  FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
  WHERE n.nspname = {schema}
),
checks(check_name, state, detail) AS (
  SELECT 'monitor_role',
         CASE WHEN NOT EXISTS (SELECT 1 FROM mon) THEN 'violation'
              WHEN (SELECT rolcanlogin OR rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls FROM mon)
                THEN 'violation'
              WHEN NOT pg_catalog.pg_has_role((SELECT oid FROM mon), 'pg_read_all_stats', 'USAGE') THEN 'violation'
              ELSE 'ok' END,
         'NOLOGIN, no elevated attributes, inherits pg_read_all_stats'
  UNION ALL
  SELECT 'monitor_role_members',
         CASE WHEN NOT EXISTS (SELECT 1 FROM mon) THEN 'violation'
              WHEN EXISTS (SELECT 1 FROM pg_catalog.pg_auth_members m WHERE m.roleid = (SELECT oid FROM mon))
                THEN 'violation' ELSE 'ok' END,
         coalesce((SELECT 'members: ' || pg_catalog.string_agg(m.member::regrole::text, ', ')
                   FROM pg_catalog.pg_auth_members m WHERE m.roleid = (SELECT oid FROM mon)), 'no members')
  UNION ALL
  SELECT 'runtime_roles',
         CASE WHEN EXISTS (SELECT 1 FROM runtime WHERE oid IS NULL OR rolsuper) THEN 'violation'
              WHEN EXISTS (SELECT 1 FROM runtime
                           WHERE pg_catalog.pg_has_role(oid, 'pg_read_all_stats', 'MEMBER')
                              OR pg_catalog.pg_has_role(oid, 'pg_monitor', 'MEMBER')
                              OR coalesce(pg_catalog.pg_has_role(oid, (SELECT oid FROM mon), 'MEMBER'), false))
                THEN 'violation' ELSE 'ok' END,
         'exist, not superuser, not members of {MONITOR_ROLE}/pg_read_all_stats/pg_monitor'
  UNION ALL
  SELECT 'database_owner',
         CASE WHEN r.rolsuper THEN 'ok'
              WHEN pg_catalog.pg_has_role(d.datdba, 'pg_read_all_stats', 'MEMBER')
                OR coalesce(pg_catalog.pg_has_role(d.datdba, (SELECT oid FROM mon), 'MEMBER'), false)
                THEN 'violation' ELSE 'ok' END,
         'owner ' || d.datdba::regrole::text || ' is not a member of {MONITOR_ROLE}/pg_read_all_stats'
  FROM pg_catalog.pg_database d JOIN pg_catalog.pg_roles r ON r.oid = d.datdba
  WHERE d.datname = pg_catalog.current_database()
  UNION ALL
  SELECT 'schema',
         CASE WHEN n.oid IS NULL THEN 'violation'
              WHEN n.nspowner <> (SELECT oid FROM mon) THEN 'violation'
              WHEN EXISTS (SELECT 1 FROM pg_catalog.aclexplode(coalesce(n.nspacl, pg_catalog.acldefault('n', n.nspowner))) a
                           WHERE a.grantee <> n.nspowner
                             AND (a.grantee = 0 OR a.privilege_type <> 'USAGE'
                                  OR a.grantee NOT IN (SELECT oid FROM runtime WHERE oid IS NOT NULL)))
                THEN 'violation'
              WHEN EXISTS (SELECT 1 FROM runtime WHERE oid IS NOT NULL
                           AND NOT pg_catalog.has_schema_privilege(oid, n.oid, 'USAGE')) THEN 'violation'
              ELSE 'ok' END,
         'owned by {MONITOR_ROLE}; USAGE only for runtime roles; no CREATE for others'
  FROM (SELECT 1) AS one LEFT JOIN pg_catalog.pg_namespace n ON n.nspname = {schema}
  UNION ALL
  SELECT 'ext_schema',
         CASE WHEN n.oid IS NULL THEN 'violation'
              WHEN NOT (SELECT rolsuper FROM pg_catalog.pg_roles WHERE oid = n.nspowner) THEN 'violation'
              WHEN EXISTS (SELECT 1 FROM runtime WHERE oid IS NOT NULL
                           AND pg_catalog.has_schema_privilege(oid, n.oid, 'USAGE')) THEN 'violation'
              WHEN pg_catalog.has_schema_privilege('public', n.oid, 'USAGE') THEN 'violation'
              ELSE 'ok' END,
         'superuser-owned; no USAGE for PUBLIC or runtime roles'
  FROM (SELECT 1) AS one LEFT JOIN pg_catalog.pg_namespace n ON n.nspname = {ext}
  UNION ALL
  SELECT 'functions',
         CASE WHEN EXISTS (SELECT 1 FROM pg_catalog.unnest({expected_functions}) AS e(sig)
                           WHERE e.sig NOT IN (SELECT signature FROM fn)
                             AND e.sig <> {_literal_signature(f"{SCHEMA}.db_statements(integer)")})
                THEN 'violation'
              WHEN EXISTS (SELECT 1 FROM fn WHERE signature NOT IN (SELECT pg_catalog.unnest({expected_functions})))
                THEN 'violation'
              WHEN EXISTS (SELECT 1 FROM fn
                           WHERE proowner <> (SELECT oid FROM mon) OR NOT prosecdef
                              OR proconfig IS DISTINCT FROM ARRAY['{SEARCH_PATH}']::text[])
                THEN 'violation'
              WHEN EXISTS (SELECT 1 FROM fn, LATERAL pg_catalog.aclexplode(coalesce(fn.proacl, pg_catalog.acldefault('f', fn.proowner))) a
                           WHERE a.grantee <> fn.proowner
                             AND (a.grantee = 0 OR a.grantee NOT IN (SELECT oid FROM runtime WHERE oid IS NOT NULL)))
                THEN 'violation'
              WHEN EXISTS (SELECT 1 FROM fn, runtime WHERE runtime.oid IS NOT NULL
                           AND NOT pg_catalog.has_function_privilege(runtime.oid, fn.oid, 'EXECUTE'))
                THEN 'violation'
              ELSE 'ok' END,
         coalesce((SELECT pg_catalog.string_agg(signature, ', ' ORDER BY signature) FROM fn), 'none')
  UNION ALL
  SELECT 'other_objects',
         CASE WHEN EXISTS (SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                           WHERE n.nspname = {schema}) THEN 'violation' ELSE 'ok' END,
         'no tables/views/sequences in {SCHEMA}'
  UNION ALL
  SELECT 'contract_version',
         CASE WHEN EXISTS (SELECT 1 FROM fn WHERE signature = {_literal_signature(f"{SCHEMA}.contract_version()")})
              THEN 'ok' ELSE 'violation' END,
         'v{CONTRACT_VERSION}'
  UNION ALL
  SELECT 'statements',
         CASE WHEN EXISTS (SELECT 1 FROM fn WHERE signature = {_literal_signature(f"{SCHEMA}.db_statements(integer)")})
              THEN 'ok' ELSE 'unavailable' END,
         coalesce((SELECT 'pg_stat_statements in schema ' || n.nspname || ' owned by ' || n.nspowner::regrole::text
                   FROM pg_catalog.pg_extension e JOIN pg_catalog.pg_namespace n ON n.oid = e.extnamespace
                   WHERE e.extname = 'pg_stat_statements'), 'pg_stat_statements not installed')
)
SELECT check_name, state, detail FROM checks;
"""


def _literal_signature(signature: str) -> str:
    # regprocedure::text는 search_path에 없는 스키마를 접두로 붙여 `ops_monitor.db_statements(integer)` 모양을 낸다.
    return "'" + signature.replace("'", "") + "'"


def smoke_sql(runtime_role: str, *, statements: bool = False) -> str:
    """runtime 역할로 함수를 실제로 불러 본다(transaction 안 `SET LOCAL ROLE`, 끝나면 rollback). `statements`면
    `db_statements(1)`도 부른다 — 함수가 있어도 `shared_preload_libraries`에 확장이 없으면 여기서 실패한다."""

    role = _ident(runtime_role)
    statement_line = (
        f"SELECT 'smoke_statements', 'ok', 'rows=' || pg_catalog.count(*) FROM {SCHEMA}.db_statements(1);\n"
        if statements else ""
    )
    return f"""
BEGIN;
SET LOCAL ROLE {role};
SELECT 'smoke_activity', CASE WHEN pg_catalog.count(*) >= 1 THEN 'ok' ELSE 'violation' END, 'rows=' || pg_catalog.count(*)
FROM {SCHEMA}.db_activity();
SELECT 'smoke_locks', 'ok', 'rows=' || pg_catalog.count(*) FROM {SCHEMA}.db_locks();
SELECT 'smoke_contract', CASE WHEN {SCHEMA}.contract_version() = {CONTRACT_VERSION} THEN 'ok' ELSE 'violation' END,
       'v' || {SCHEMA}.contract_version();
{statement_line}ROLLBACK;
"""


# ── 실행 ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Instance:
    """docker exec로 붙을 공용 PostgreSQL — 컨테이너·admin 역할·포트·bootstrap DB."""

    container: str
    admin_role: str
    port: str
    bootstrap_db: str = "postgres"

    def __post_init__(self) -> None:
        if not _CONTAINER_NAME.match(self.container):
            raise OpsMonitorError("container name has an unexpected shape")
        if not _ROLE_NAME.match(self.admin_role):
            raise OpsMonitorError("admin role has an unexpected shape")
        if not self.port.isdigit():
            raise OpsMonitorError("port must be numeric")
        _ident(self.bootstrap_db)


def _child_environment() -> dict[str, str]:
    environment = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"}
    for name in ("DOCKER_CONFIG", "DOCKER_HOST", "XDG_RUNTIME_DIR"):
        value = os.environ.get(name, "").strip()
        if value:
            environment[name] = value
    return environment


def run_psql(instance: Instance, database: str, sql: str, *, single_transaction: bool,
             timeout: float = _PSQL_TIMEOUT_SECONDS) -> tuple[int, str, str]:
    """SQL을 stdin으로 넣는다(argv에 SQL이 없다). 반환: (종료 코드, stdout, stderr)."""

    command = [
        "docker", "exec", "-i", "--user", "postgres", instance.container,
        "psql", "--username", instance.admin_role, "--port", instance.port, "--dbname", database,
        "--no-psqlrc", "--quiet", "--tuples-only", "--no-align", "--field-separator", _FIELD_SEPARATOR,
        "--set", "ON_ERROR_STOP=1",
    ]
    if single_transaction:
        command.append("--single-transaction")
    command += ["--file", "-"]
    try:
        completed = subprocess.run(
            command, input=sql, cwd="/", env=_child_environment(), capture_output=True, text=True,
            check=False, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return 124, "", f"psql timed out after {timeout:.0f}s"
    except OSError as exc:
        return 127, "", f"cannot run docker: {exc.strerror or exc}"
    return completed.returncode, completed.stdout, completed.stderr


def local_instance(config: Mapping[str, Any] | None = None) -> Instance:
    """이 호스트의 공용 PostgreSQL — registry 컨테이너 이름, admin·포트는 라이브 컨테이너 설정에서 읽는다."""

    config = registry.load_targets_config() if config is None else config
    spec = config["containers"].get(SHARED_POSTGRES_CONTAINER)
    if not spec:
        raise OpsMonitorError(f"registry has no {SHARED_POSTGRES_CONTAINER} container")
    name = str(spec["name"])
    inspected = _inspect(name)
    if inspected is None:
        raise OpsMonitorError(f"cannot inspect container {name} (absent, or Docker daemon not reachable)")
    if not _live_runs_postgres_server(inspected):
        raise OpsMonitorError(f"container {name} is not running a postgres server")
    admin = _env_map(inspected).get("POSTGRES_USER", "").strip()
    port = _discover_port(inspected)
    if not admin or port is None:
        raise OpsMonitorError(f"cannot read POSTGRES_USER/port from container {name}")
    bootstrap = _env_map(inspected).get("POSTGRES_DB", "").strip() or "postgres"
    return Instance(container=name, admin_role=admin, port=port, bootstrap_db=bootstrap)


def _database_exists(instance: Instance, database: str) -> bool | None:
    code, out, _ = run_psql(
        instance, instance.bootstrap_db,
        f"SELECT 1 FROM pg_catalog.pg_database WHERE datname = {_literal(database)};",
        single_transaction=False,
    )
    if code != 0:
        return None
    return out.strip() == "1"


@dataclass
class DatabaseResult:
    app: str
    database: str
    state: Literal["ok", "violation", "unavailable", "error", "absent"]
    checks: list[dict[str, str]] = field(default_factory=list)
    message: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {"app": self.app, "database": self.database, "state": self.state, "checks": self.checks,
                "message": self.message}


def _scrub(stderr: str) -> str:
    """psql 오류 문구에서 NOTICE·CONTEXT 줄을 걷고 마지막 오류만 남긴다(SQL 본문이 화면에 쏟아지지 않게)."""

    lines = [line for line in stderr.splitlines() if line.startswith(("ERROR:", "FATAL:", "psql:"))]
    return (lines[-1] if lines else stderr.strip().splitlines()[-1] if stderr.strip() else "unknown error")[:500]


def provision(apps: Sequence[ops_console.OpsConsoleApp], instance: Instance, *, dry_run: bool = False
              ) -> tuple[bool, list[DatabaseResult]]:
    """모니터 역할을 맞춘 뒤 앱 DB마다 provision. 반환: (전체 성공, DB별 결과)."""

    results: list[DatabaseResult] = []
    if dry_run:
        return True, [DatabaseResult(item.app, item.database, "ok", message="dry-run: not applied") for item in apps]
    code, _, err = run_psql(instance, instance.bootstrap_db, role_sql(), single_transaction=True)
    if code != 0:
        return False, [DatabaseResult("*", instance.bootstrap_db, "error", message=f"monitor role: {_scrub(err)}")]
    ok = True
    for item in apps:
        exists = _database_exists(instance, item.database)
        if exists is None:
            results.append(DatabaseResult(item.app, item.database, "error", message="cannot list databases"))
            ok = False
            continue
        if not exists:
            # 그 앱이 이 호스트에 있다고 registry가 말하는데 DB가 없다 — 앱 db-init 전이다. 만들지 않는다.
            results.append(DatabaseResult(item.app, item.database, "absent",
                                          message="database does not exist on this instance (run the app db-init first)"))
            ok = False
            continue
        code, _, err = run_psql(instance, item.database, provision_sql(item.database, item.runtime_roles),
                                single_transaction=True)
        if code != 0:
            results.append(DatabaseResult(item.app, item.database, "error", message=_scrub(err)))
            ok = False
            continue
        results.append(DatabaseResult(item.app, item.database, "ok", message="provisioned"))
    return ok, results


def verify(apps: Sequence[ops_console.OpsConsoleApp], instance: Instance) -> tuple[bool, list[DatabaseResult]]:
    """DB마다 불변 조건과 runtime 역할 smoke. `unavailable`(statements)은 실패로 세지 않는다."""

    results: list[DatabaseResult] = []
    ok = True
    for item in apps:
        exists = _database_exists(instance, item.database)
        if not exists:
            results.append(DatabaseResult(item.app, item.database, "absent" if exists is False else "error",
                                          message="database does not exist on this instance"
                                          if exists is False else "cannot list databases"))
            ok = False
            continue
        code, out, err = run_psql(instance, item.database, verify_sql(item.database, item.runtime_roles),
                                  single_transaction=False)
        if code != 0:
            results.append(DatabaseResult(item.app, item.database, "error", message=_scrub(err)))
            ok = False
            continue
        checks = _parse(out)
        if all(check["state"] != "violation" for check in checks) and any(
            c["check"] == "functions" and c["state"] == "ok" for c in checks
        ):
            statements = any(c["check"] == "statements" and c["state"] == "ok" for c in checks)
            for role in item.runtime_roles:
                code, smoke_out, err = run_psql(instance, item.database, smoke_sql(role, statements=statements),
                                                single_transaction=False)
                if code != 0:
                    checks.append({"check": f"smoke:{role}", "state": "violation", "detail": _scrub(err)})
                else:
                    checks += [{**c, "check": f"{c['check']}:{role}"} for c in _parse(smoke_out)]
        states = {check["state"] for check in checks}
        state: Literal["ok", "violation", "unavailable"] = (
            "violation" if "violation" in states else "unavailable" if "unavailable" in states else "ok"
        )
        if state == "violation":
            ok = False
        results.append(DatabaseResult(item.app, item.database, state, checks))
    return ok, results


def _parse(out: str) -> list[dict[str, str]]:
    rows = []
    for line in out.splitlines():
        parts = line.split(_FIELD_SEPARATOR, 2)
        if len(parts) == 3:
            rows.append({"check": parts[0], "state": parts[1], "detail": parts[2]})
    return rows
